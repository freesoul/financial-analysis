"""Unified generic research and valuation orchestrator: ``invest analyze TICKER``."""

# ruff: noqa: E501
# pylint: disable=line-too-long,too-many-lines

from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import os
import re
import tempfile
import time
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from functools import wraps
from pathlib import Path

from .. import progress
from ..artifacts import iso_utc
from ..cases.stock_valuation import GENERIC_SCENARIOS, _country_exposure, _fallback_assumptions
from ..company.ai import OpenAIClient
from ..config import env, fixtures_dir, load_dotenv, sec_user_agent
from ..data.http import CachedHttpClient, offline_mode_requested
from ..data.market_reference import MarketReference
from ..data.sec import SecEdgarClient
from ..dependencies.cold_start import resolve_unseen_company
from ..dependencies.research import ResearchConfig, ResearchExecutor
from ..errors import ProviderError, ValidationError
from ..resources import data_json
from ..valuation.decision import freeze_valuation
from ..valuation.engine import methodology_audit_for, value_company
from ..valuation.external import compare_frozen_to_external, fetch_external_analyst_checks
from ..valuation.forecast_ai import propose_forecast_assumptions
from ..valuation.inputs import build_cost_of_capital, build_profile
from ..valuation.methods import build_base_assumptions, build_frozen_valuation_payload
from .accounting import apply_accounting_bridge_to_actuals, assess_accounting_bridge, verify_accounting_bridge_effect
from .acquisition import _profile_snapshot, estimate_robust_beta
from .bounded_guidance_extraction import ai_disclosure_extractor, derive_driver_targets, derive_guidance_targets, rebuild_guidance_with_extracted_commitments
from .classification import classify_company
from .dependencies import run_generic_dependency_research
from .disclosed_sensitivities import extract_disclosed_sensitivities
from .economic_validation import run_adversarial_review, validate_adversarial_review, validate_economic_forecast
from .eligibility import assess_eligibility
from .equibles import (
    acquire_equibles_evidence,
    compare_forward_consensus,
    enrich_equibles_package,
)
from .evidence import run_initial_acquisition
from .financial_reconciliation import prepare_financial_package_evidence
from .financials import acquire_financial_package
from .forecast_challenge_evidence import run_forecast_challenge_evidence_check
from .geopolitical import investigate_geopolitical_exposure
from .guidance import (
    build_structured_guidance,
    compare_guidance_to_forecast,
    guidance_assumption_hints,
    management_quality_from_ledger,
    summary_for_research,
)
from .news import assess_events_with_evidence, assess_news_evidence
from .operating_drivers import apply_driver_forecast, extract_operating_drivers, merge_extracted_driver_facts, propose_driver_forecast
from .peers import discover_peers
from .reliability import _compute_claim_bounds, _confidence_and_uncertainty, assess_cost_of_capital_valuation_reliability
from .research import build_company_research
from .research_loop import (
    collect_research_gaps,
    make_dependencies_adapter,
    make_deterministic_dependencies_callback,
    make_geopolitical_adapter,
    make_guidance_adapter,
    make_guidance_extraction_adapter,
    make_operating_driver_extraction_adapter,
    make_operating_drivers_adapter,
    make_segment_adapter,
    research_policy_for_depth,
    run_research_loop,
)
from .stability import _metrics_from_run, run_forecast_stability
from .translation import assess_translation_treatment, build_eligibility_provenance

DEPTH_HORIZONS = {"quick": 5, "standard": 7, "deep": 10}
REQUIRED_CLAIM_KEYS = ("cash_and_equivalents", "total_debt")
REQUIRED_CLAIM_UNRESOLVED_STATUSES = set(data_json("analysis/financial_claim_rules.json")["required_claim_unresolved_statuses"])


def redflags_integration_summary(analysis: dict) -> dict:
    """Return the issuer-wide red-flag gate for screening and portfolio consumers."""
    consequences = analysis.get("redflag_consequences") or {}
    assessment = (analysis.get("red_flags") or {}).get("assessment") or {}
    return {
        "purchase_eligibility": assessment.get("purchase_eligibility", "unassessed"),
        "severity_by_cause": {cause: row["max_severity"] for cause, row in (consequences.get("by_cause") or {}).items() if row.get("actionable_count")},
        "coverage_overall": (analysis.get("redflag_coverage") or {}).get("overall", "unassessed"),
        "critical_coverage_fraction": ((analysis.get("redflag_coverage") or {}).get("critical_coverage") or {}).get("assessed_fraction"),
        "critical_unassessed_rules": ((analysis.get("redflag_coverage") or {}).get("critical_coverage") or {}).get("unassessed_rules") or [],
        "research_request_count": len(analysis.get("redflag_research_requests") or []),
        "manual_review": bool((analysis.get("eligibility") or {}).get("manual_review_required") or (consequences.get("purchase_eligibility") or {}).get("requires_manual_review")),
        "blocking_causes": list(consequences.get("critical_causes") or []),
    }


def attach_redflags_to_analysis(analysis: dict):
    """Lazy proxy to the red-flag adapter (kept module-level for patching/tests).

    The redflags adapter imports ``analyze_ticker`` for its convenience path, so a static
    top-level import here would create an analysis<->redflags cycle; resolve it on first use.
    """
    import importlib  # pylint: disable=import-outside-toplevel

    return importlib.import_module("invest.redflags.context_builder").attach_redflags_to_analysis(analysis)


def _integrate_redflags(result: dict) -> None:
    """Attach the service result and trace only explicitly linked forecast revisions."""
    advanced = attach_redflags_to_analysis(result)
    # Service objects are useful internally, but an analysis is a JSON report artifact.
    for key in ("findings", "all_findings"):
        advanced[key] = [finding.to_dict() for finding in advanced[key]]
    revisions = ((result.get("forecast") or {}).get("economic_validation") or {}).get("revisions") or []
    references = []
    for finding in advanced["findings_dict"]:
        if finding.get("status") not in {"warning", "serious", "critical"}:
            continue
        rule = finding["rule_id"]
        linked = [row for row in revisions if row.get("revised_values") is not None and (row.get("redflag_rule_id") == rule or rule in (row.get("redflag_rule_ids") or []))]
        finding["already_reflected_in_forecasts"] = bool(linked)
        finding["forecast_revision_metrics"] = [row.get("metric") for row in linked]
        references.append(
            {
                "rule_id": rule,
                "already_reflected_in_forecasts": bool(linked),
                "forecast_revision_metrics": finding["forecast_revision_metrics"],
                "treatment": "forecast_revision" if linked else "downside_scenario_review",
            }
        )
    advanced["findings"] = copy.deepcopy(advanced["findings_dict"])
    advanced["all_findings"] = copy.deepcopy(advanced["findings_dict"])
    consequences = copy.deepcopy(advanced["consequence"])
    consequences["coverage"] = advanced["coverage"]
    consequences["issuer_purchase_eligibility"] = advanced["assessment"]["purchase_eligibility"]
    consequences["valuation_haircut"] = None
    consequences["forecast_and_scenario_references"] = references
    result["red_flags"] = advanced
    result["redflag_coverage"] = advanced["coverage"]
    result["redflag_research_requests"] = advanced.get("research_requests") or []
    result["redflag_consequences"] = consequences
    for flag in (result.get("research") or {}).get("red_flags") or []:
        flag["superseded_by_advanced_model"] = True
    (result.get("valuation_model") or {}).setdefault("redflag_scenario_references", references)


def _measured_horizon(history_cagr, actuals: dict) -> int:
    """Choose a forecast horizon from business economics (growth durability and reinvestment).

    Deliberately independent of research depth so quick/standard/deep comparisons differ in research
    breadth, not in forecast length. Bounded to a small, defensible range.
    """
    growth = float(history_cagr) if isinstance(history_cagr, (int, float)) else 0.0
    revenue = float(actuals.get("revenue") or 0.0)
    capex = float(actuals.get("capex") or 0.0)
    reinvest = capex / revenue if revenue else 0.0
    if growth >= 0.15 and reinvest >= 0.03:
        return 7
    if growth >= 0.08:
        return 6
    return 5


def _verify_or_revert_accounting_bridge(
    profile: dict,
    bridge: dict,
    *,
    unadjusted_actuals: dict,
    assumptions: list[dict],
    horizon: int,
    interventions: list[str],
    evidence_by_id: dict | None = None,
) -> tuple[dict, dict]:
    """Verify the applied accounting bridge and revert it unless the FCFF counterfactual passes.

    Only an applied-and-verified bridge may affect the forecast, reinvestment, cash flows and intrinsic
    value. When verification fails or cannot be computed, the pre-bridge actuals are restored and the
    bridge is marked not applied, so a mis-verified adjustment cannot reach valuation.
    """
    verification = verify_accounting_bridge_effect(
        unadjusted_actuals=unadjusted_actuals,
        adjusted_actuals=profile["actuals"],
        bridge=bridge,
        assumptions=assumptions,
        horizon=horizon,
        evidence_by_id=evidence_by_id,
    )
    if not bridge.get("applies_to_forecast") or verification.get("status") == "verified":
        return bridge, verification
    status = str(verification.get("status") or "unverified")
    profile["actuals"] = unadjusted_actuals
    verification["reverted"] = True
    verification["effective_applies_to_forecast"] = False
    effective = dict(bridge)
    effective["applies_to_forecast"] = False
    effective["reverted"] = True
    effective["revert_reason"] = status
    effective["verification_status"] = status
    effective["limitation"] = f"Accounting bridge reverted because verification did not pass ({status}): {verification.get('note') or 'no verified FCFF effect'}"
    if effective.get("reliability_cap") is None:
        effective["reliability_cap"] = "partial"
    intervention = f"accounting_bridge_reverted_{status}"
    if intervention not in interventions:
        interventions.append(intervention)
    return effective, verification


def _assumption_values_signature(assumptions: list[dict]) -> tuple:
    """Comparable (metric, values) signature used to detect whether revalidation changed the path."""
    signature = []
    for row in assumptions or []:
        if isinstance(row, dict):
            signature.append((str(row.get("metric") or ""), tuple(float(v) for v in (row.get("values") or []) if isinstance(v, (int, float)))))
    return tuple(sorted(signature))


def _revalidate_final_forecast_after_bridge(
    profile: dict,
    assumptions: list[dict],
    economic_validation: dict,
    *,
    history: list[dict],
    peers: dict,
    evidence: list[dict],
    conditions: dict,
    dependencies: dict,
    horizon: int,
    accounting_bridge: dict,
    unadjusted_actuals: dict,
    evidence_by_id: dict | None = None,
    ai_validation: dict | None = None,
    interventions: list[str] | None = None,
) -> tuple[dict, dict, list[dict], dict]:
    """Verify the accounting bridge, then revalidate the exact forecast path valuation consumes.

    Bounded loop (at most two bridge verifications / economic revalidations, plus one terminal
    settle when a late bridge revert restores unadjusted actuals): apply bridge -> verify ->
    revalidate accepted assumptions on bridged actuals -> if assumptions changed, re-verify the
    bridge with the revised path. Every original/revision/failure transition is recorded in the
    returned trace and merged into the final validation record. Unsupported paths are never
    silently consumed: material failures from the final revalidation govern publication.
    """
    final_assumptions = assumptions
    final_validation = economic_validation
    trace: list[dict] = []
    verification: dict = {}
    validation_on_bridged_actuals = False
    for attempt in range(2):
        accounting_bridge, verification = _verify_or_revert_accounting_bridge(
            profile,
            accounting_bridge,
            unadjusted_actuals=unadjusted_actuals,
            assumptions=final_assumptions,
            horizon=horizon,
            interventions=interventions if interventions is not None else [],
            evidence_by_id=evidence_by_id,
        )
        if not accounting_bridge.get("applies_to_forecast"):
            trace.append({"attempt": attempt + 1, "bridge_status": "not_applied_or_reverted", "verification_status": verification.get("status")})
            break
        revalidation = validate_economic_forecast(
            profile=profile,
            assumptions=final_assumptions,
            ai_validation=ai_validation or {},
            history=history,
            peers=peers,
            evidence=evidence,
            conditions=conditions,
            dependencies=dependencies,
            horizon=horizon,
        )
        new_assumptions = revalidation.get("accepted_assumptions", final_assumptions)
        changed = _assumption_values_signature(new_assumptions) != _assumption_values_signature(final_assumptions)
        trace.append(
            {
                "attempt": attempt + 1,
                "bridge_status": "applied_and_verified",
                "verification_status": verification.get("status"),
                "assumptions_changed": changed,
                "changed_metrics": sorted({str(r.get("metric")) for r in (revalidation.get("revisions") or []) if isinstance(r, dict)}),
                "material_validation_failures": list(revalidation.get("material_validation_failures") or []),
            }
        )
        final_validation = revalidation
        final_assumptions = new_assumptions
        validation_on_bridged_actuals = True
        if not changed:
            break
    else:
        # Bounded attempts exhausted with a changed path: verify the bridge once against the
        # final consumed assumptions; settle on restored actuals if that verification reverts.
        accounting_bridge, verification = _verify_or_revert_accounting_bridge(
            profile,
            accounting_bridge,
            unadjusted_actuals=unadjusted_actuals,
            assumptions=final_assumptions,
            horizon=horizon,
            interventions=interventions if interventions is not None else [],
            evidence_by_id=evidence_by_id,
        )
        trace.append(
            {
                "attempt": "final_verify",
                "bridge_status": "applied_and_verified" if accounting_bridge.get("applies_to_forecast") else "not_applied_or_reverted",
                "verification_status": verification.get("status"),
            }
        )
        if accounting_bridge.get("applies_to_forecast"):
            validation_on_bridged_actuals = True
    if not accounting_bridge.get("applies_to_forecast") and validation_on_bridged_actuals:
        # Bridge reverted after a revalidation on bridged actuals: actuals are restored, so run
        # one terminal revalidation on the restored (consumed) actuals and consume its path.
        revalidation = validate_economic_forecast(
            profile=profile,
            assumptions=final_assumptions,
            ai_validation=ai_validation or {},
            history=history,
            peers=peers,
            evidence=evidence,
            conditions=conditions,
            dependencies=dependencies,
            horizon=horizon,
        )
        trace.append(
            {
                "attempt": "terminal_on_restored_actuals",
                "bridge_status": "not_applied_or_reverted",
                "assumptions_changed": _assumption_values_signature(revalidation.get("accepted_assumptions", final_assumptions)) != _assumption_values_signature(final_assumptions),
                "material_validation_failures": list(revalidation.get("material_validation_failures") or []),
            }
        )
        final_validation = revalidation
        final_assumptions = revalidation.get("accepted_assumptions", final_assumptions)
    merged = dict(final_validation)
    merged["post_bridge_revalidations"] = trace
    merged["pre_bridge_validation"] = {
        "revisions": list((economic_validation or {}).get("revisions") or []),
        "material_validation_failures": list((economic_validation or {}).get("material_validation_failures") or []),
        "publication_status": (economic_validation or {}).get("publication_status"),
    }
    if trace and trace is not final_validation.get("post_bridge_revalidations"):
        merged["revisions"] = [
            *(final_validation.get("revisions") or []),
            *[
                {**row, "source": "pre_bridge_validation"}
                for row in ((economic_validation or {}).get("revisions") or [])
                if isinstance(row, dict) and row not in (final_validation.get("revisions") or [])
            ],
        ]
    return accounting_bridge, verification, final_assumptions, merged


def _deterministic_adversarial_validation(
    adversarial: dict,
    *,
    evidence_by_id: dict | None = None,
    assumptions=None,
    actuals=None,
    economic_validation: dict | None = None,
) -> dict:
    """Return the embedded validated adversarial result, computing it deterministically once if absent.

    Cached legacy reviews without a validated result are validated here from their content and
    the supplied context; the single returned object is passed to both confidence scoring and
    eligibility so both decisions use identical blocking/credible counts.
    """
    existing = adversarial.get("validation") if isinstance(adversarial, dict) else None
    if isinstance(existing, dict) and existing.get("schema") == "adversarial_review_validation_v1":
        return existing
    return validate_adversarial_review(
        adversarial if isinstance(adversarial, dict) else {},
        evidence_by_id=evidence_by_id,
        assumptions=assumptions,
        actuals=actuals,
        forecast={"warnings": list((economic_validation or {}).get("warnings") or [])} if isinstance(economic_validation, dict) else None,
    )


def _check_adversarial_disclosure(adversarial, *, ai_client, assumptions, evidence, evidence_by_id, profile, identity, economic_validation, http, as_of) -> None:
    """Check one issuer disclosure and revalidate the unchanged forecast only on new evidence."""
    cik = identity.get("cik")
    owner = profile.get("company_id")
    if not (cik and owner and http is not None and ai_client is not None and adversarial.get("ok")):
        return

    def acquire_filing(request):
        executor = ResearchExecutor(http, config=ResearchConfig(max_requests=1, max_items_per_request=3), existing_evidence=evidence)
        catalog = {"companies": {owner: {"cik": cik, "name": identity.get("name") or owner, "tickers": [identity.get("ticker") or owner]}}}
        return executor.execute([{**request, "company_id": owner}], catalog, as_of=as_of, company_id=owner)

    check = run_forecast_challenge_evidence_check(
        ai_client=ai_client,
        adversarial_validation=adversarial.get("validation") or {},
        assumptions=assumptions,
        evidence=evidence,
        profile=profile,
        subject={**identity, "company_id": owner},
        as_of=as_of,
        acquire_filing=acquire_filing,
    )
    adversarial["disclosure_check"] = check
    new_evidence = [row for row in check.get("verified_evidence", []) if row["evidence_id"] not in evidence_by_id] if check.get("revalidate_once") else []
    if not new_evidence:
        return
    evidence.extend(new_evidence)
    evidence_by_id.update((row["evidence_id"], row) for row in new_evidence)
    raw_challenges = list(adversarial.get("material_challenges") or [])
    target_index = (check.get("selected_challenge") or {}).get("challenge_index")
    # A supporting disclosure is not evidence *for* the challenge. Contradictory evidence
    # may support it, but only the existing validator can decide whether it changes the gate.
    if check.get("evidence_disposition") == "decisive_contradiction" and isinstance(target_index, int) and 0 <= target_index < len(raw_challenges) and isinstance(raw_challenges[target_index], dict):
        challenge = raw_challenges[target_index]
        ids = challenge.get("evidence_ids") if isinstance(challenge.get("evidence_ids"), list) else []
        raw_challenges[target_index] = {**challenge, "evidence_ids": list(dict.fromkeys([*ids, *(row["evidence_id"] for row in new_evidence)]))}
    validation = validate_adversarial_review(
        {**adversarial, "material_challenges": raw_challenges},
        evidence_by_id=evidence_by_id,
        assumptions=assumptions,
        actuals=profile.get("actuals"),
        forecast={"warnings": list(economic_validation.get("warnings") or [])},
    )
    adversarial["validation"] = validation
    adversarial["validated_material_challenges"] = [dict(row.get("raw") or {}) for row in validation["challenges"] if row.get("status") == "validated_material"]
    check["revalidated"] = True


def _sensitivity_grid_values(sensitivity) -> list[float]:
    """Collect numeric value-per-share outcomes from deterministic sensitivity grids."""
    values: list[float] = []
    if not isinstance(sensitivity, dict):
        return values
    for grid in sensitivity.values():
        if not isinstance(grid, dict):
            continue
        for row in grid.get("cells") or []:
            for cell in (row or {}).get("cells") or []:
                if isinstance(cell, dict) and cell.get("value") is not None and cell.get("error") is None:
                    try:
                        values.append(float(cell["value"]))
                    except (TypeError, ValueError):
                        continue
    return values


def _ensure_valuation_refusal(valuation: dict) -> None:
    """Never return an empty valuation without an actionable refusal signal."""
    if valuation.get("base_value_per_share") is None and not valuation.get("value_range_per_share"):
        valuation["refused"] = True
    if valuation.get("refused"):
        valuation["refusal_reason"] = (
            valuation.get("refusal_reason")
            or next((reason for reason in valuation.get("refusal_reasons") or [] if reason), None)
            or ("valuation_produced_no_base_value" if valuation.get("base_value_per_share") is None else "valuation_refused_without_reason")
        )


def _refused_valuation(reason: str) -> dict:
    """Explicit refusal envelope for a valuation that could not be produced from verified inputs."""
    return {
        "template_id": None,
        "status": "refused",
        "applicable": False,
        "refused": True,
        "refusal_reason": reason,
        "refusal_reasons": [reason],
        "base_value_per_share": None,
        "base_equity_value": None,
        "base_upside_downside_pct": None,
        "methods": [],
        "methods_applicable": [],
        "scenarios": {},
    }


def _refused_valuation_reliability(reason: str) -> dict:
    return {"status": "refused", "central_estimate_refused": True, "refusal_reasons": [reason]}


def _valuation_refusal_from_error(exc: ValidationError) -> dict:
    """Convert a controlled valuation validation failure into an explicit valuation refusal.

    ``ModelValidationError`` subclasses ``ValidationError``, so missing/unresolved inputs raised by
    either class are covered. The engine message becomes the published refusal reason.
    """
    message = str(exc)
    if "archetype" in message and "requires" in message:
        return _refused_valuation(f"specialized_archetype_inputs_missing:{exc}")
    return _refused_valuation(message)


def _unresolved_required_claims(actuals: dict) -> list[str]:
    """Required bridge claims that a verified valuation would refuse (missing is never zero)."""
    statuses = actuals.get("claim_statuses") or {}
    return [key for key in REQUIRED_CLAIM_KEYS if actuals.get(key) is None or statuses.get(key) in REQUIRED_CLAIM_UNRESOLVED_STATUSES]


def _missing_claim_refusal(exc: ValidationError, actuals: dict) -> str | None:
    """Return the refusal message when ``exc`` is the claim-bridge missing-input refusal."""
    message = str(exc)
    if any(f"{key} is missing/unresolved" in message for key in _unresolved_required_claims(actuals)):
        return message
    return None


def _build_profile_with_deferred_claim_refusal(
    company: dict,
    assumptions: dict,
    cap_data: dict,
    *,
    company_id: str,
    ticker: str,
    reference=None,
    as_of=None,
) -> tuple[dict, str | None]:
    """Build the valuation profile while deferring an unresolved-claim bridge refusal.

    ``build_profile`` correctly refuses an EV-to-equity bridge when a material claim is unresolved.
    That refusal must not abort the research pipeline: build the profile with a construction-only
    placeholder, restore the honest observations, and mark the claim bridge refused so the valuation
    step publishes an explicit refusal instead of defaulting debt to zero.
    """
    try:
        return build_profile(company, assumptions, cap_data, company_id=company_id, ticker=ticker, reference=reference, as_of=as_of), None
    except ValidationError as exc:
        actuals = company.get("actuals") or {}
        refusal = _missing_claim_refusal(exc, actuals)
        if refusal is None:
            raise
        missing = _unresolved_required_claims(actuals)
        placeholder = copy.deepcopy(company)
        placeholder["actuals"] = copy.deepcopy(actuals)
        statuses = dict(placeholder["actuals"].get("claim_statuses") or {})
        for key in missing:
            placeholder["actuals"][key] = 0.0
            statuses[key] = "verified_zero"
        placeholder["actuals"]["claim_statuses"] = statuses
        profile = build_profile(placeholder, assumptions, cap_data, company_id=company_id, ticker=ticker, reference=reference, as_of=as_of)
        rate = float(profile.get("reporting_to_valuation_rate") or 1.0)
        for key in missing:
            value = actuals.get(key)
            profile["actuals"][key] = float(value) / rate if isinstance(value, (int, float)) else None
        original_statuses = dict(actuals.get("claim_statuses") or {})
        profile["actuals"]["claim_statuses"] = original_statuses
        claims = dict(profile["claims"])
        for key in missing:
            claims[key] = None
        if "cash_and_equivalents" in missing:
            claims["excess_cash"] = None
        claim_statuses = dict(claims.get("claim_statuses") or {})
        claim_statuses.update({key: original_statuses.get(key) or "missing_unresolved" for key in missing})
        claims["claim_statuses"] = claim_statuses
        claims["unresolved_claims"] = sorted(set(claims.get("unresolved_claims") or []) | set(missing))
        claims["bridge_conditional"] = True
        claims["valuation_status"] = "refused_unresolved_claims"
        claims["refused"] = True
        claims["refusal_reason"] = refusal
        claims["warnings"] = [
            *(claims.get("warnings") or []),
            *(f"claim_status:{key}:{claim_statuses[key]}" for key in missing),
            f"claim_refused:{refusal}",
        ]
        profile["claims"] = claims
        return profile, refusal


def _value_company_with_refusal(
    profile: dict,
    cost_cap: dict,
    *,
    base_assumptions: list[dict],
    assumptions_fixture: dict,
    valuation_assumptions_all: dict,
    evidence_by_id: dict,
    peer_metrics: dict,
    ai_validation: dict,
    horizon: int,
    dependency_schedule_provider=None,
) -> dict:
    """Invoke the valuation engine, degrading controlled validation failures to a refusal.

    Only recognized missing-input refusals are converted; invalid models propagate.
    """
    try:
        return value_company(
            profile,
            cost_cap,
            base_assumptions=base_assumptions,
            assumptions_fixture=assumptions_fixture,
            valuation_assumptions_all=valuation_assumptions_all,
            evidence_by_id=evidence_by_id,
            peer_metrics=peer_metrics,
            ai_validation=ai_validation,
            horizon=horizon,
            dependency_schedule_provider=dependency_schedule_provider,
        )
    except ValidationError as exc:
        message = str(exc)
        if not (
            "is missing/unresolved" in message
            or message.startswith("missing forecast assumptions:")
            or "requires common equity and an explicit ROE path" in message
            or "requires reported FFO or real-estate depreciation" in message
            or "requires sourced recurring/maintenance capex" in message
        ):
            raise
        refusal = _valuation_refusal_from_error(exc)
        refusal["methodology_audit"] = methodology_audit_for(profile, refusal)
        return refusal


def _analysis_status(  # pylint: disable=unused-argument
    *,
    price_available: bool,
    valuation_refused: bool,
    point_estimate_justified: bool,
    research: dict,
    financial_package: dict,
    market: dict,  # pylint: disable=unused-argument
    material_validation_failed: bool = False,
    valuation_refusal_reason: str | None = None,
) -> dict:
    """Classify the run as complete/partial/failed/refused (never an apparently successful empty report)."""
    research_sections = [key for key, value in (research or {}).items() if value]
    has_research = len(research_sections) >= 3
    has_financials = bool((financial_package.get("company_inputs") or {}).get("actuals"))
    independence_note = "Statement, fundamental and research analysis proceeds independently of market price; valuation is explicitly refused when price-derived inputs are unavailable."
    if not has_financials and not has_research and not price_available:
        return {
            "status": "failed",
            "label": "Failed",
            "reason": "no market price and no financial statement research could be acquired",
            "sections_present": research_sections,
            "note": independence_note,
        }
    if material_validation_failed:
        return {
            "status": "conditional_valuation",
            "label": "Conditional valuation",
            "reason": valuation_refusal_reason or "the accepted forecast could not be reconstructed/re-validated; valuation published only conditionally (repair or refusal required)",
            "sections_present": research_sections,
            "note": independence_note,
        }
    if price_available and not valuation_refused and point_estimate_justified:
        return {
            "status": "complete",
            "label": "Complete",
            "reason": "price acquired and a fully bounded valuation was published",
            "sections_present": research_sections,
            "note": independence_note,
        }
    if price_available:
        return {
            "status": "partial",
            "label": "Partial",
            "reason": valuation_refusal_reason or "price acquired but valuation was refused or bounded; see refusal reasons",
            "sections_present": research_sections,
            "note": independence_note,
        }
    if valuation_refused and has_research:
        return {
            "status": "refused",
            "label": "Refused (valuation)",
            "reason": valuation_refusal_reason or "market price unavailable; valuation refused while independent research proceeded",
            "sections_present": research_sections,
            "note": independence_note,
        }
    return {
        "status": "partial",
        "label": "Partial",
        "reason": "market price unavailable; independent research proceeded",
        "sections_present": research_sections,
        "note": independence_note,
    }


def _load_cap_data(fixtures: Path) -> dict:
    path = fixtures / "valuation" / "cost_of_capital_data.json"
    if not path.exists():
        raise ValidationError(f"missing shared cost-of-capital fixture: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _market_reference(http: CachedHttpClient) -> MarketReference:
    """Verified-provider FX/risk-free resolver for currencies not in the snapshot."""
    return MarketReference(http, env("FRED_API_KEY"))


def _available_template_ids() -> list[str]:
    """Template ids present in the valuation registry (for AI candidate validation)."""
    from ..valuation.library import build_template_registry  # pylint: disable=import-outside-toplevel

    return [spec["template_id"] for spec in build_template_registry().specs()]


def _is_specialized_archetype(archetype: str) -> bool:
    """Use the SAME canonical resolver as the valuation engine (no substring drift)."""
    from ..valuation.archetypes import is_specialized  # pylint: disable=import-outside-toplevel

    return is_specialized(archetype)


def _apply_publication_gate(result: dict) -> dict:
    """Withhold authoritative headline valuation fields when the point estimate is not publishable.

    The full calculation remains available under ``diagnostic_valuation`` with explicit reasons and
    limitations. Headline fields (base value, upside/downside, investment attractiveness, valuation
    ranges/scenarios and internal-vs-external comparison) are masked consistently for JSON, Markdown
    and downstream consumers when ``eligibility.point_estimate_publishable`` is false.
    """
    eligibility = result.get("eligibility") or {}
    valuation = result.get("valuation") if isinstance(result.get("valuation"), dict) else {}
    model = result.get("valuation_model") if isinstance(result.get("valuation_model"), dict) else {}
    publishable = eligibility.get("point_estimate_publishable")
    published = result.get("base_value_per_share_published")
    has_diagnostic_calc = (
        valuation.get("base_value_per_share") is not None or result.get("base_value_per_share_conditional") is not None
        or bool(valuation.get("value_range_per_share")) or bool(result.get("diagnostic_valuation"))
    )
    withheld = publishable is False
    if publishable is None:
        # Fixtures/tests without the full eligibility state: respect the legacy publication flag.
        withheld = (not result.get("point_estimate_justified", True)) and (published is None) and has_diagnostic_calc
    result["publication"] = {
        "point_estimate_publishable": bool(publishable) if publishable is not None else not withheld,
        "authoritative_valuation_fields_withheld": bool(withheld),
        "diagnostic_valuation_available": bool(withheld and has_diagnostic_calc),
        "basis": "eligibility.point_estimate_publishable and analysis_status publication gate",
    }
    if not withheld:
        result["publication"]["reason"] = None
        return result
    if not has_diagnostic_calc:
        # No computed value exists (e.g. explicit refusal): preserve refusal semantics and clear
        # any residual headline fields.
        result["base_value_per_share_published"] = None
        result["point_estimate_justified"] = False
        result["publication"]["reason"] = "valuation_refused_or_unavailable"
        return result

    reasons = list(result.get("point_estimate_refusal_reasons") or [])
    for blocker in eligibility.get("analytical_blockers") or []:
        if blocker not in reasons:
            reasons.append(blocker)
    if eligibility.get("conditional_valuation") and "conditional_valuation_not_publishable_as_point_estimate" not in reasons:
        reasons.append("conditional_valuation_not_publishable_as_point_estimate")
    if eligibility.get("valuation_financially_defensible") is False and "valuation_not_financially_defensible" not in reasons:
        reasons.append("valuation_not_financially_defensible")
    if eligibility.get("forecast_economically_supported") is False and "forecast_not_economically_supported" not in reasons:
        reasons.append("forecast_not_economically_supported")
    if not reasons:
        reasons.append("point_estimate_not_publishable_by_eligibility")
    result["point_estimate_refusal_reasons"] = reasons
    limitations = [str(item) for item in (eligibility.get("analytical_blockers") or [])]
    if eligibility.get("conditional_valuation"):
        limitations.append("conditional_valuation")
    if eligibility.get("manual_review_required"):
        limitations.append("manual_review_required")

    if not isinstance(result.get("diagnostic_valuation"), dict):
        result["diagnostic_valuation"] = {
            "label": "Diagnostic valuation only — not publishable as an authoritative point estimate",
            "base_value_per_share": valuation.get("base_value_per_share"),
            "base_value_per_share_conditional": result.get("base_value_per_share_conditional"),
            "base_upside_downside_pct": valuation.get("base_upside_downside_pct"),
            "valuation_range": copy.deepcopy(model.get("valuation_range")),
            "value_range_per_share": copy.deepcopy(valuation.get("value_range_per_share")),
            "scenarios": copy.deepcopy(model.get("scenarios")),
            "methods": copy.deepcopy(valuation.get("methods")),
            "investment_attractiveness": copy.deepcopy(model.get("investment_attractiveness")),
            "external_comparison": copy.deepcopy((result.get("external_analyst_comparison") or {}).get("comparison")),
        }
    diagnostic = result["diagnostic_valuation"]
    diagnostic.update(
        {
            "available": True,
            "currency": valuation.get("valuation_currency") or (result.get("profile") or {}).get("valuation_currency"),
            "reasons": reasons,
            "limitations": limitations,
            "authoritative_publication": False,
            "note": (
                "These are diagnostic calculations only. They are not an authoritative point estimate, "
                "are not eligible for valuation-driven allocation, and must not be presented as published "
                "intrinsic value or investment attractiveness."
            ),
        }
    )

    result["base_value_per_share_published"] = None
    result["point_estimate_justified"] = False
    result["base_value_per_share_conditional"] = result.get("base_value_per_share_conditional", valuation.get("base_value_per_share"))
    valuation["base_value_per_share"] = None
    if "value_range_per_share" in valuation:
        valuation["value_range_per_share"] = None
    valuation["base_upside_downside_pct"] = None
    valuation["publication_status"] = "diagnostic_only_not_publishable"
    valuation["diagnostic_only"] = True
    valuation["diagnostic_reference"] = "diagnostic_valuation"
    model["valuation_range"] = None
    attractiveness = dict(model.get("investment_attractiveness") or {})
    if attractiveness:
        for key in ("base_upside_downside_pct", "bear_upside_downside_pct", "bull_upside_downside_pct", "internal_vs_external_pct"):
            attractiveness[key] = None
        attractiveness["withheld"] = True
        attractiveness["diagnostic_reference"] = "diagnostic_valuation.investment_attractiveness"
        attractiveness["note"] = "Investment attractiveness and upside/downside are withheld because the point estimate is not publishable; diagnostic calculations remain under diagnostic_valuation."
        model["investment_attractiveness"] = attractiveness
    scenarios = model.get("scenarios")
    if isinstance(scenarios, dict):
        for sid, row in scenarios.items():
            if not isinstance(row, dict):
                continue
            row["diagnostic_only"] = True
            row["diagnostic_reference"] = f"diagnostic_valuation.scenarios.{sid}"
            for key in ("value_per_share", "upside_downside_pct", "value_change_vs_base_per_share"):
                row[key] = None
    comparison = (result.get("external_analyst_comparison") or {}).get("comparison")
    if isinstance(comparison, dict) and isinstance(comparison.get("difference"), dict):
        diff = comparison["difference"]
        for key in ("internal_value_per_share", "internal_vs_external_pct", "difference_per_share", "direction"):
            diff[key] = None
        diff["internal_comparison_withheld"] = True
        diff["withheld_reason"] = "internal valuation is diagnostic only and not publishable"
    status = dict(result.get("analysis_status") or {})
    status["status"] = "conditional_valuation"
    status["label"] = "Conditional / diagnostic valuation"
    status["reason"] = "valuation was mathematically computed but is not publishable as an authoritative point estimate: " + "; ".join(reasons[:5])
    result["analysis_status"] = status
    result["publication"]["reason"] = "; ".join(reasons[:5])
    result["publication"]["diagnostic_reference"] = "diagnostic_valuation"
    return result


def _issuer_domicile_from_evidence(evidence: list[dict]) -> dict | None:
    """Extract issuer domicile from primary filing text, not the listing venue.

    Foreign private issuers frequently trade as ADRs in the United States, and provider
    profiles report the listing country ("United States") as the company country. The
    issuer's own cover/business text ("incorporated in", "organized under the laws of",
    "headquartered in <city>, <country>") is stronger evidence of economic domicile.
    """
    from .geopolitical import _canonical_geography_loose  # pylint: disable=import-outside-toplevel

    patterns = (
        (3, re.compile(r"\b(?:incorporated|organized|domiciled)\s+(?:in|under the laws of)\s+(?:the\s+)?((?:[A-Z][A-Za-z]+\s*){1,3})(?=[\s.,;]|$)")),
        (2, re.compile(r"\bheadquartered\s+in\s+(?:[^.;\n]{0,80}?,\s*)?(?:the\s+)?((?:[A-Z][A-Za-z]+\s*){1,3})(?=[\s.,;]|$)")),
        (1, re.compile(r"\bprincipal executive offices?\s+(?:are\s+)?(?:located\s+)?(?:in|at)\s+(?:[^.;\n]{0,80}?,\s*)?(?:the\s+)?((?:[A-Z][A-Za-z]+\s*){1,3})(?=[\s.,;]|$)")),
    )
    candidates: list[tuple[int, str, str]] = []
    for record in evidence or []:
        if record.get("kind") not in {"filing_excerpt", "earnings_release_excerpt"}:
            continue
        text = str(record.get("text") or "")
        if not text:
            continue
        for priority, pattern in patterns:
            for match in pattern.finditer(text):
                subject_context = re.split(r"[.!?]", text[max(0, match.start() - 120) : match.start()])[-1].lower()
                if re.search(r"\b(?:subsidiar(?:y|ies)|affiliate|joint venture|portfolio company|investee|predecessor)\b", subject_context):
                    continue
                raw = re.sub(r"\s+", " ", match.group(1)).strip(" .,;:")
                canonical = _canonical_geography_loose(raw)
                if not canonical or canonical in {"Rest of world", "Other", "Other countries", "Other regions", "Other geographies", "EMEA", "Asia", "Europe", "Americas", "Asia Pacific"}:
                    continue
                candidates.append((priority, canonical, str(record.get("evidence_id") or "")))
                break
            if candidates and candidates[-1][0] == priority:
                break
    if not candidates:
        return None
    candidates.sort(key=lambda item: -item[0])
    top_priority = candidates[0][0]
    unique = list(dict.fromkeys(canonical for priority, canonical, _eid in candidates if priority == top_priority))
    if len(unique) != 1:
        # Contradictory domicile statements: do not override the profile country silently.
        return None
    return {"country": unique[0], "basis": "issuer_filing_text", "evidence_id": candidates[0][2]}


def _segment_decision(classification, profile: dict) -> dict:
    """Decide SOTP vs consolidated for a possibly multi-business company.

    Uses classification ``segment_hints`` and any sourced segment revenue already
    on the profile (``profile['segment_financials']``). When segment revenue is not
    sourced, returns a disclosed consolidated decision — segments are never
    fabricated to force a SOTP.
    """
    from ..valuation.segments import Segment, SegmentPlan, assess_segmentation, reconcile_segment_identities  # pylint: disable=import-outside-toplevel

    hints = [hint for hint in (getattr(classification, "segment_hints", []) or []) if isinstance(hint, dict)]
    sourced = {str(key): value for key, value in (profile.get("segment_financials") or {}).items() if isinstance(value, dict)}
    sourced_classifications = {str(row.get("name") or ""): row for row in (getattr(classification, "segment_classifications", []) or []) if isinstance(row, dict) and row.get("name")}
    # Reconcile narrative segment identities to source XBRL member names before matching revenue.
    generic_hint = re.compile(
        r"^(?:single|one|sole|only)\s+(?:reportable\s+|operating\s+)?segment$|^(?:all\s+other|other|corporate)\s*(?:segment)?$",
        re.IGNORECASE,
    )
    meaningful_hints = [h for h in hints if str(h.get("name") or "").strip() and not generic_hint.match(str(h.get("name") or "").strip())]
    identity = reconcile_segment_identities([str(h.get("name") or "") for h in meaningful_hints], list(sourced))
    segments: list[Segment] = []
    used_sources: set[str] = set()
    for hint in meaningful_hints:
        hint_name = str(hint.get("name") or "")
        match = identity["matches"].get(hint_name)
        source_name = match["source"] if match else None
        fin: dict = {}
        if source_name:
            fin = sourced.get(source_name) or {}
            used_sources.add(source_name)
        elif hint_name in sourced:
            fin = sourced.get(hint_name) or {}
            source_name = hint_name
            used_sources.add(source_name)
        segments.append(
            Segment(
                name=hint_name,
                business_model=str(hint.get("business_model") or "unknown"),
                revenue=fin.get("revenue"),
                ebitda=fin.get("ebitda"),
            )
        )
    # Retain sourced segment rows that had no narrative hint (e.g. a stale "single reportable
    # segment" hint while inline-XBRL discloses multiple reportable segments). Sourced rows keep
    # their raw identity and are never invented.
    for source_name, fin in sourced.items():
        if source_name in used_sources or not isinstance(fin, dict):
            continue
        if fin.get("revenue") is None and fin.get("ebitda") is None:
            continue
        row_meta = sourced_classifications.get(source_name) or {}
        segments.append(
            Segment(
                name=source_name,
                business_model=str(row_meta.get("business_model") or row_meta.get("archetype") or "unknown"),
                revenue=fin.get("revenue"),
                ebitda=fin.get("ebitda"),
            )
        )
    plan = SegmentPlan(
        primary_archetype=str(profile.get("archetype") or "operating company"),
        secondary_archetypes=[h.get("business_model") for h in meaningful_hints if h.get("business_model")],
        segments=segments,
    )
    decision = assess_segmentation(
        plan,
        {"revenue": profile.get("segment_consolidated_revenue") if profile.get("segment_consolidated_revenue") is not None else (profile.get("actuals") or {}).get("revenue")},
    )
    decision["segment_identity_reconciliation"] = {
        "matches": identity["matches"],
        "unmatched_hints": identity["unmatched_hints"],
        "unmatched_sources": identity["unmatched_sources"],
        "conflicts": identity["conflicts"],
    }
    return decision


def _acquire_specialized_inputs(archetype: str, profile: dict, financial_package: dict) -> dict:
    """Assemble specialized-template inputs from already-acquired evidence.

    This is the "search existing evidence" step of the missing-input loop. Anything
    that genuinely cannot be sourced is left absent so the specialized dispatch
    refuses explicitly (never fabricated). Bank/REIT inputs already flow from the
    profile; the others are largely filing-specific and remain to be sourced by a
    targeted provider acquisition before they can be used.
    """
    from ..valuation.archetypes import canonical_family  # pylint: disable=import-outside-toplevel

    # Canonical-first (WP3): a taxonomy-valid canonical archetype on the profile wins over
    # free-text archetype wording. Managed care requires segment and regulated-capital
    # inputs; consolidated book value and ROE are not substitutes.
    family = canonical_family(str(profile.get("canonical_archetype") or archetype))
    actuals = profile.get("actuals") or {}
    claims = profile.get("claims") or {}
    inputs: dict = {}
    if family == "insurer":
        inputs["book_value_common_equity"] = actuals.get("stockholders_equity")
        inputs["normalized_roe"] = actuals.get("roe")
    if family == "commodity":
        inputs["sustaining_capex"] = actuals.get("capex")
        inputs["tax_rate"] = actuals.get("cash_tax_rate")
    if family == "utility":
        inputs["opex"] = actuals.get("operating_expense")
        inputs["tax_rate"] = actuals.get("cash_tax_rate")
    if family == "reit":
        # Assemble an explicitly-sourced REIT base from statements already acquired. Reported
        # FFO/AFFO reconciliations are non-GAAP and usually absent from XBRL; when they are not
        # available, valuation refuses on named inputs instead of fabricating AFFO.
        existing_reit = dict(profile.get("reit_inputs") or {})
        dep = actuals.get("depreciation_amortization")
        if dep is None:
            history_dep = None
            for row in reversed(financial_package.get("company_inputs", {}).get("history") or []):
                history_dep = (row.get("metrics") or {}).get("depreciation_amortization")
                if history_dep is not None:
                    break
            if history_dep is not None:
                fx_rate = float(profile.get("reporting_to_valuation_rate") or financial_package.get("fx_translation", {}).get("reporting_per_valuation") or 1.0)
                dep = float(history_dep) / fx_rate if fx_rate > 0 else None
        operating_income = actuals.get("operating_income")
        derived: dict = {
            "net_income_common": actuals.get("net_income"),
            "depreciation_amortization": dep,
        }
        if operating_income is not None and dep is not None:
            derived["adjusted_ebitda"] = float(operating_income) + float(dep)
            derived["adjusted_ebitda_basis"] = "operating_income_plus_depreciation_amortization_proxy"
        derived.update(existing_reit)
        profile["reit_inputs"] = derived
        inputs["reit_inputs"] = derived
    inputs["net_debt"] = (claims.get("total_debt") or 0.0) - (claims.get("excess_cash") or 0.0)
    return inputs


def _peer_beta_data(peers: dict) -> dict:
    peer_rows = []
    for ticker, row in sorted((peers.get("peer_metrics") or {}).items()):
        if not row.get("included"):
            continue
        if row.get("beta") is None or row.get("debt_to_equity") is None:
            continue
        peer_rows.append({"peer": ticker, "beta": row.get("beta"), "debt_to_equity": row.get("debt_to_equity"), "tax_rate": 0.21})
    return {"peers": peer_rows}


def _peer_metrics_for_engine(peers: dict) -> dict:
    metrics = {}
    for ticker, row in sorted((peers.get("peer_metrics") or {}).items()):
        # Peer-multiple valuation requires credible economic comparability: only peers that PASS the
        # economic-similarity gate (not merely beta-eligible / insufficient-evidence) may set multiples.
        if not row.get("peer_multiple_eligible", row.get("included")):
            continue
        source = row.get("source") or {}
        metrics[ticker] = {
            "evToEBITDA": row.get("ev_ebitda"),
            "evToEBIT": row.get("ev_ebit"),
            "pe": row.get("pe"),
            "source_url": source.get("profile_source") or source.get("provider") or "",
            "period_end": row.get("period_end"),
            "accounting_standard": row.get("accounting_standard"),
        }
    return {"metrics": metrics}


def _terminal_fixture(fallback: dict, saved_terminal: dict) -> dict:
    fixture = copy.deepcopy(fallback)
    for metric, record in (saved_terminal or {}).items():
        fixture[metric] = record["value"]
    return fixture


def _dependency_summary(dependencies: dict) -> dict:
    coverage = dependencies.get("coverage", {})
    rows = []
    for row in dependencies.get("dependencies", [])[:10]:
        rows.append(
            {
                "edge_id": row.get("edge_id"),
                "mechanism": row.get("mechanism"),
                "financial_line": row.get("financial_line"),
                "estimation_method": row.get("estimation_method"),
                "quantified": row.get("quantified"),
                "direction_status": row.get("direction_status"),
                "lifecycle": row.get("lifecycle"),
                "blocked_reason": row.get("blocked_reason") or (row.get("lifecycle") or {}).get("blocked_reason"),
                "blocked_detail": row.get("blocked_detail") or (row.get("lifecycle") or {}).get("blocked_detail"),
                "next_evidence": row.get("next_evidence") or (row.get("lifecycle") or {}).get("next_evidence"),
                "scenario_activated": row.get("scenario_activated"),
                "material_inactive": row.get("material_inactive"),
                "uncertainty": row.get("uncertainty"),
                "evidence_ids": row.get("evidence_ids"),
                "scenario_contributions": row.get("scenario_contributions"),
            }
        )
    return {
        "accepted_edges": coverage.get("accepted_edges"),
        "discovered_edges": coverage.get("discovered_edges"),
        "validated_edges": coverage.get("validated_edges"),
        "quantitative_edges": coverage.get("quantitative_edges"),
        "qualitative_edges": coverage.get("qualitative_edges"),
        "compiled_active_dependencies": coverage.get("compiled_active_dependencies"),
        "compiled_active_quantitative_dependencies": coverage.get("compiled_active_quantitative_dependencies"),
        "dependencies_affecting_financial_statements": coverage.get("dependencies_affecting_financial_statements"),
        "dependencies_affecting_valuation": coverage.get("dependencies_affecting_valuation"),
        "compiled_active_quantitative_affecting_financial_statements": coverage.get("compiled_active_quantitative_affecting_financial_statements"),
        "compiled_active_quantitative_affecting_valuation": coverage.get("compiled_active_quantitative_affecting_valuation"),
        "scenario_activated_dependencies": coverage.get("scenario_activated_dependencies"),
        "scenario_activated_quantitative_dependencies": coverage.get("scenario_activated_quantitative_dependencies"),
        "edges_by_blocked_reason": coverage.get("edges_by_blocked_reason"),
        "material_inactive_dependencies": coverage.get("material_inactive_dependencies"),
        "material_inactive_blocked_edges": coverage.get("material_inactive_blocked_edges"),
        "isolated_sensitivity_coverage": coverage.get("isolated_sensitivity_coverage"),
        "basis_alias_resolutions": coverage.get("basis_alias_resolutions"),
        "graph_reconciliation": dependencies.get("graph_reconciliation"),
        "research_rounds": len(coverage.get("research_rounds", [])),
        "stopping_reasons": coverage.get("stopping_reasons"),
        "materials": rows,
        "unquantified": dependencies.get("qualitative_dependencies", [])[:5],
    }


def _geo_period(financial_package: dict) -> str | None:
    """Derive an FYxxxx reporting period label from the annual filing date, if present."""
    report_date = str((financial_package.get("company_inputs", {}).get("annual_filing") or {}).get("report_date") or "")
    return f"FY{report_date[:4]}" if len(report_date) >= 4 else None


def _is_business_segment_axis(axis: str) -> bool:
    text = str(axis or "").lower()
    if not text or "productorservice" in text or "geograph" in text:
        return False
    return "businesssegment" in text or "reportablesegment" in text or "segment" in text


def _select_inline_group(groups: list, kind: str) -> dict | None:
    """Pick the best reconciled dimensional group for a kind from inline-XBRL output."""
    candidates = []
    for group in groups or []:
        if not isinstance(group, dict) or group.get("kind") != kind:
            continue
        members = [m for m in group.get("members") or [] if isinstance(m, dict) and not m.get("possible_subtotal") and m.get("value_m") is not None]
        if not members:
            continue
        reconciled = (group.get("reconciliation") or {}).get("status") == "reconciled"
        axis = str(group.get("axis") or "").lower()
        if kind == "geography":
            no_subdimensions = 2 if not group.get("other_dimensions") else 0
            axis_pref = 3 if "geograph" in axis else (1 if "statement" in axis else 0)
            axis_pref += no_subdimensions
        elif "businesssegment" in axis:
            axis_pref = 4
        elif "segment" in axis:
            axis_pref = 3
        elif "productorservice" in axis:
            axis_pref = 2
        elif "statement" in axis:
            axis_pref = 1
        else:
            axis_pref = 0
        candidates.append(((1 if reconciled else 0, len(members), axis_pref), group, members))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    return {"group": candidates[0][1], "members": candidates[0][2]}


def _inline_segment_financials(financial_package: dict) -> dict:
    """Name -> revenue map (valuation currency millions) from inline-XBRL segment facts."""
    selected = _select_inline_group(financial_package.get("segment_financials") or [], "segment")
    if not selected:
        return {}
    group = selected["group"]
    if not _is_business_segment_axis(group.get("axis") or ""):
        # Product/service or geographic disaggregation is revenue mix, not reportable operating
        # segments; using it for SOTP would sum overlapping dimensions.
        return {}
    rate = float(financial_package.get("fx_translation", {}).get("reporting_per_valuation") or 1.0)
    out: dict = {}
    for member in selected["members"]:
        name = str(member.get("member_name") or member.get("member") or "").strip()
        if not name or name in out:
            continue
        value_m = float(member["value_m"]) / rate
        out[name] = {
            "revenue": value_m,
            "source": "inline_xbrl_10k",
            "period_end": group.get("period_end"),
            "concept": group.get("concept"),
            "axis": group.get("axis"),
            "reconciliation": group.get("reconciliation"),
        }
    return out


def _inline_geography_rows(financial_package: dict) -> list[dict]:
    """Structured geography revenue rows (reporting currency millions) from inline XBRL."""
    selected = _select_inline_group(financial_package.get("geography_revenue") or [], "geography")
    if not selected:
        return []
    group = selected["group"]
    period = f"FY{str(group.get('period_end'))[:4]}" if group.get("period_end") else _geo_period(financial_package)
    rows = []
    for member in selected["members"]:
        name = str(member.get("member_name") or member.get("member") or "").strip()
        if not name:
            continue
        rows.append(
            {
                "name": name,
                "geography": name,
                "revenue": float(member.get("value_m")),
                "metric": "revenue",
                "period": period or (str(group.get("period_end") or "")[:10] or None),
                "source": "inline_xbrl_geography",
                "concept": member.get("concept") or group.get("concept"),
                "source_url": group.get("source_url"),
                "available_at": group.get("available_at"),
                "evidence_ids": [],
            }
        )
    return rows


def _news_primary_evidence(evidence: list[dict]) -> list[dict]:
    """Accessible evidence records eligible to corroborate news discovery leads."""
    excluded = {"news_headline", "news_excerpt"}
    rows = []
    for record in evidence or []:
        if not isinstance(record, dict) or record.get("kind") in excluded:
            continue
        if not (record.get("text") or record.get("excerpt")):
            continue
        rows.append(record)
    return rows


def _guidance_metrics_series(history_rows: list[dict]) -> dict:
    """Build the metric period series expected by guidance extraction from annual history."""
    series: dict = {}
    for row in history_rows or []:
        period_end = str(row.get("period_end") or "")
        metrics = row.get("metrics") or {}
        if not period_end:
            continue
        for metric in ("revenue", "gross_profit", "cogs", "operating_income", "net_income", "operating_cash_flow", "capex", "diluted_shares", "shares_outstanding"):
            value = metrics.get(metric)
            if isinstance(value, (int, float)):
                series.setdefault(metric, []).append((period_end, float(value)))
    return series


def _news_items_from_evidence(evidence: list[dict], company_id: str) -> list[dict]:
    """Map news/earnings evidence records into the news-assessment item shape."""
    items = []
    for record in evidence or []:
        kind = str(record.get("kind") or "")
        if kind not in {"news_headline", "news_excerpt", "earnings_release_excerpt", "press_release_excerpt"}:
            continue
        items.append(
            {
                "title": record.get("title"),
                "summary": record.get("text") or record.get("excerpt"),
                "text": record.get("text"),
                "url": record.get("url"),
                "publisher": record.get("publisher") or (record.get("metadata") or {}).get("publisher"),
                "published": (record.get("metadata") or {}).get("published")
                or record.get("published")
                or record.get("published_at")
                or (record.get("metadata") or {}).get("published_at")
                or record.get("available_at"),
                "kind": kind,
                "evidence_id": record.get("evidence_id"),
                "company_id": record.get("company_id") or company_id,
            }
        )
    return items


def _news_date(value) -> datetime | None:
    try:
        try:
            date = datetime.fromisoformat(str(value))
        except ValueError:
            date = parsedate_to_datetime(str(value))
        return date.astimezone(UTC) if date.tzinfo else None
    except (TypeError, ValueError, OverflowError):
        return None


def _acquire_news_rss(*, http, identity: dict, market: dict, evidence: list[dict], as_of: datetime, depth: str, budget: dict, max_items: int = 15) -> dict:
    """Acquire one bounded RSS result set; undated and post-cutoff items are excluded."""
    result = {"evidence": [], "new_usable_evidence_count": 0, "requests": 0, "cost_eur": 0.0, "error": None}
    if depth not in {"standard", "deep"} or http is None:
        return result
    if any(
        row.get("kind") == "news_headline" and (date := _news_date((row.get("metadata") or {}).get("published") or row.get("published"))) and as_of - timedelta(days=90) <= date <= as_of
        for row in evidence
    ):
        return result
    if budget["remaining_http_requests"] < 1 or budget["remaining_document_bytes"] < 1:
        result["error"] = "news_rss: budget exhausted"
        return result
    terms = [str(market.get(key) or "").strip() for key in ("industry", "sector")]
    query = " ".join([identity.get("name") or identity.get("ticker") or "", *[term for term in terms if term][:2]])
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode({"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"})
    result["requests"] = 1
    try:
        response = http.get(url, provider="news_rss")
        if response.status != 200:
            raise ValueError(f"HTTP {response.status}")
        root = ET.fromstring(response.body)
        remaining = budget["remaining_document_bytes"]
        for item in root.findall(".//item")[:max_items]:
            title = re.sub(r"\s+", " ", item.findtext("title") or "").strip()
            published = _news_date(item.findtext("pubDate"))
            if not title or not published or published > as_of:
                continue
            link = (item.findtext("link") or "").strip()
            snippet = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", item.findtext("description") or "")).strip()[:1000]
            text = f"{title}. {snippet}"[:1200]
            size = len(text.encode("utf-8"))
            if size > remaining:
                break
            remaining -= size
            digest = hashlib.sha256(f"{title}:{link}".encode()).hexdigest()[:10]
            result["evidence"].append(
                {
                    "evidence_id": f"RES_NEWS_{identity.get('ticker') or identity.get('company_id')}_{digest}",
                    "company_id": identity.get("company_id"),
                    "kind": "news_headline",
                    "provider": "Public RSS (Google News)",
                    "publisher": item.findtext("source") or "news publisher",
                    "title": title,
                    "text": text,
                    "url": link or url,
                    "source_url": link or url,
                    "locator": f"RSS query {query!r} published {published.isoformat()}",
                    "available_at": published.isoformat(),
                    "numeric_use_allowed": False,
                    "metadata": {"published": published.isoformat(), "query": query, "numeric_use_allowed": False},
                }
            )
        result["new_usable_evidence_count"] = len(result["evidence"])
    except Exception as exc:  # pylint: disable=broad-exception-caught
        result["error"] = f"news_rss {url}: {type(exc).__name__}: {exc}"
    return result


def _run_r9_research_loop(
    *,
    depth: str,
    state: dict,
    as_of,
    acquisition=None,
    http=None,
    identity=None,
    market=None,
    financial_package=None,
    geo_segments=None,
    conditions=None,
    profile=None,
    classification=None,
    history_rows=None,
    ai_client=None,
) -> dict:
    """Execute bounded evidence-gathering adapters (news, SEC guidance, deterministic re-extraction)."""
    policy = research_policy_for_depth(depth)
    acquisition = acquisition if acquisition is not None else state
    identity = identity or {}
    market = market or {}
    financial_package = financial_package or {}
    evidence = acquisition.setdefault("evidence", [])
    attempted_news = False
    sec_bounds = {"quick": (4, 3), "standard": (8, 6), "deep": (12, 10)}
    max_docs, max_rels = sec_bounds.get(depth, (6, 4))
    owner = identity.get("company_id") or state.get("company_id")
    cik = identity.get("cik")
    use_disclosure_ai = bool(owner and ai_client is not None and depth in {"standard", "deep"} and not offline_mode_requested())
    attempted_extraction: set[str] = set()
    sec_guidance_adapter = (
        make_guidance_adapter(
            cik=cik,
            http_client=http,
            evidence_source=evidence,
            financial_package=financial_package,
            metrics_series=_guidance_metrics_series(history_rows or []),
            currency=financial_package.get("reporting_currency"),
            subject_id=owner,
            max_documents=max_docs,
            max_releases=max_rels,
        )
        if cik and http is not None
        else None
    )

    def news_adapter(_gap, _state, budget):
        nonlocal attempted_news
        if attempted_news:
            return {"error": "news_rss already attempted", "requests": 0, "cost_eur": 0.0}
        attempted_news = True
        result = _acquire_news_rss(http=http, identity=identity, market=market, evidence=evidence, as_of=as_of, depth=depth, budget=budget)
        all_evidence = [*evidence, *result["evidence"]]
        assessment = assess_news_evidence(
            items=_news_items_from_evidence(all_evidence, identity.get("company_id")),
            identity=identity,
            as_of=as_of,
            primary_evidence=_news_primary_evidence(evidence),
        )
        if result["error"]:
            assessment["limitations"].append(result["error"])
        events = [event for event in assessment["events"] if event.get("verdict") not in {"irrelevant", "stale"}]
        result.update({"resolved": bool(events), "state_updates": {"news": {**assessment, "items": events}}})
        return result

    def deterministic_guidance(gap, st, budget):
        sec_result = None
        if sec_guidance_adapter is not None:
            sec_result = sec_guidance_adapter(gap, st, budget)
            if sec_result.get("resolved") or sec_result.get("evidence") or sec_result.get("state_updates"):
                return sec_result
        guidance = build_structured_guidance(
            {"evidence": evidence, "financial_package": financial_package},
            as_of=as_of.isoformat() if hasattr(as_of, "isoformat") else str(as_of),
            currency=financial_package.get("reporting_currency"),
            subject_id=owner,
        )
        result = {"state_updates": {"guidance": guidance}, "resolved": bool(guidance.get("available")), "requests": 0, "cost_eur": 0.0}
        if isinstance(sec_result, dict):
            result["requests"] = int(sec_result.get("requests") or 0)
            if sec_result.get("provenance"):
                result["provenance"] = sec_result["provenance"]
            if not result["resolved"] and sec_result.get("error"):
                result["error"] = sec_result["error"]
                result["limitation_kind"] = sec_result.get("limitation_kind") or "source_unavailable"
                result["suggested_next_source"] = sec_result.get("suggested_next_source")
        return result

    def add_extraction(primary, gap, st, budget, *, stage):
        updates = primary.get("state_updates") or {}
        if not use_disclosure_ai or stage in attempted_extraction:
            return primary
        remaining = {
            **budget,
            "remaining_cost_eur": max(0.0, float(budget["remaining_cost_eur"]) - float(primary.get("cost_eur") or 0)),
            "remaining_http_requests": max(0, int(budget["remaining_http_requests"]) - int(primary.get("requests") or 0)),
        }
        registry = [*evidence, *(primary.get("evidence") or [])]
        common = {"evidence_source": registry, "subject_id": owner, "depth": depth, "as_of": as_of}
        patched_state = {**st, **updates}
        if stage == "guidance":
            targets, _revision = derive_guidance_targets(registry, patched_state.get("guidance"), subject_id=owner, as_of=as_of)
            if not targets:
                return primary
            adapter = make_guidance_extraction_adapter(
                extract=ai_disclosure_extractor(ai_client, role="guidance_extraction", subject_id=owner, allowed_metrics=targets),
                currency=financial_package.get("reporting_currency"),
                financial_package=financial_package,
                target_metrics=sorted(targets),
                **common,
            )
        else:
            targets = derive_driver_targets(registry, patched_state.get("operating_drivers"), subject_id=owner, as_of=as_of)
            if not targets:
                return primary
            adapter = make_operating_driver_extraction_adapter(
                extract=ai_disclosure_extractor(ai_client, role="operating_driver_extraction", subject_id=owner, allowed_metrics=targets),
                classification=st.get("classification") or {},
                segment_financials=(profile or {}).get("segment_financials") or {},
                target_kinds=sorted(targets),
                **common,
            )
        attempted_extraction.add(stage)
        extracted = adapter(gap, patched_state, remaining)
        extracted_updates = extracted.get("state_updates") or {}
        primary_error = primary.get("error")
        if not primary.get("evidence") and extracted_updates and not extracted.get("error"):
            primary_error = None
        return {
            **primary,
            "cost_eur": float(primary.get("cost_eur") or 0) + float(extracted.get("cost_eur") or 0),
            "requests": int(primary.get("requests") or 0) + int(extracted.get("requests") or 0),
            "state_updates": {**updates, **extracted_updates},
            "error": primary_error or (extracted.get("error") if not extracted_updates else None),
            "limitation_kind": extracted.get("limitation_kind") or primary.get("limitation_kind"),
            "provenance": {**(primary.get("provenance") or {}), "validated_extraction": extracted.get("provenance") or {}},
        }

    def guidance_adapter(gap, st, budget):
        return add_extraction(deterministic_guidance(gap, st, budget), gap, st, budget, stage="guidance")

    def classification_adapter(_gap, _state, _budget):
        candidate = classify_company(None, evidence, market).to_dict()
        # A deterministic candidate cannot adjudicate a previously conflicting classification on its own.
        return {"state_updates": {"classification_candidate": candidate}, "resolved": False, "requests": 0, "cost_eur": 0.0}

    def segment_extract(ev, st, _budget):  # pylint: disable=unused-argument
        segmentation = st.get("segmentation") or state.get("segmentation") or {}
        resolved = bool(segmentation) and segmentation.get("reason") not in {"insufficient_segment_evidence", "insufficient_segment_data"}
        payload = {"segmentation": segmentation, "resolved": resolved, "requests": 0, "cost_eur": 0.0}
        if not resolved:
            payload["limitation_kind"] = "known_disclosure_limitation"
        return payload

    def driver_extract(ev, st, _budget):
        classification_payload = st.get("classification") or (classification.to_dict() if classification is not None else {})
        drivers = extract_operating_drivers(
            classification=classification_payload,
            segment_financials=(profile or {}).get("segment_financials") or {},
            evidence=ev,
            as_of=as_of,
            subject_id=owner,
        )
        return {"operating_drivers": drivers, "requests": 0, "cost_eur": 0.0}

    deterministic_drivers = make_operating_drivers_adapter(extract_drivers=driver_extract, evidence_source=evidence)

    def drivers_adapter(gap, st, budget):
        return add_extraction(deterministic_drivers(gap, st, budget), gap, st, budget, stage="operating_drivers")

    def geo_assess(ev, st, _budget):
        assessment = investigate_geopolitical_exposure(
            identity=identity,
            classification=st.get("classification") or {},
            segments=geo_segments or {},
            evidence=ev,
            conditions=conditions or {},
            as_of=as_of,
        )
        risks = (assessment.get("narrative_links") or {}).get("risk_evidence") or []
        return {"geopolitical": {"assessment": assessment, "risk_evidence": risks}, "requests": 0, "cost_eur": 0.0}

    def corroboration_adapter(_gap, st, _budget):
        news = st.get("news") if isinstance(st.get("news"), dict) else {}
        events = news.get("events") or news.get("items") or []
        if not events:
            return {"error": "source_unavailable:no_events_to_corroborate", "limitation_kind": "source_unavailable", "requests": 0, "cost_eur": 0.0}
        primary = _news_primary_evidence(evidence)
        upgraded = assess_events_with_evidence(events=events, identity=identity, as_of=as_of, primary_evidence=primary)
        updated_events = upgraded.get("events") or []
        items = [event for event in updated_events if event.get("verdict") not in {"irrelevant", "stale"}]
        verified = any(event.get("verdict") in {"verified_event", "single_source"} for event in updated_events)
        updates = {
            "news": {**news, "events": updated_events, "items": items, "summary": upgraded.get("summary"), "limitations": upgraded.get("limitations")},
            "corroboration": upgraded,
        }
        return {"state_updates": updates, "resolved": verified, "corroborated": verified, "requests": 0, "cost_eur": 0.0}

    adapters = {
        "news": news_adapter,
        "corroboration": corroboration_adapter,
        "guidance": guidance_adapter,
        "classification": classification_adapter,
        "operating_drivers": drivers_adapter,
        "segments": make_segment_adapter(extract_segments=segment_extract, evidence_source=evidence),
        "geopolitical": make_geopolitical_adapter(assess=geo_assess, evidence_source=evidence),
        # WP5: deterministic callback over refreshed evidence (no AI, no re-run of dependency
        # research); promotes edges only on matched quantitative source rows, else typed refusal.
        "dependencies": make_dependencies_adapter(extract_dependencies=make_deterministic_dependencies_callback(), evidence_source=evidence),
    }
    artifact = run_research_loop(state=state, acquisition=acquisition, policy=policy, adapters=adapters, as_of=as_of)
    artifact["gaps_collected"] = [gap.to_dict() for gap in collect_research_gaps(state, as_of=as_of)]
    return artifact


def _scenario_schedule_provider(profile: dict, dependencies: dict):
    schedules = dependencies.get("scenario_schedules_reporting_currency", {})
    mapping = {"bear": "GLOBAL_CONTRACTION", "bull": "GLOBAL_STRONGER_GROWTH", "base": "baseline"}
    rate = float(profile.get("reporting_to_valuation_rate") or 1.0)

    def provider(_company_id: str, scenario_name: str, _horizon: int) -> tuple[dict | None, dict]:
        shared = mapping.get(scenario_name, scenario_name)
        schedule = schedules.get(shared)
        if not schedule or not schedule.get("lines"):
            return None, {"source": "no_quantitative_dependency_schedule_for_scenario", "shared_scenario": shared}
        # A line set with only zero/empty shocks cannot transmit scenario effects; fall back to generic overlay.
        nonzero = any(any(abs(float(value)) > 1e-12 for value in (line.get("values") or [])) for line in (schedule.get("lines") or {}).values())
        if not nonzero:
            return None, {"source": "zero_quantitative_dependency_shock_for_shared_scenario", "shared_scenario": shared}
        converted = copy.deepcopy(schedule)
        for line in converted.get("lines", {}).values():
            for key in ("values", "low_values", "high_values"):
                if key in line:
                    line[key] = [float(value) / rate for value in line[key]]
        converted["shared_scenario"] = shared
        converted["currency_conversion"] = f"{profile['reporting_currency']}_m / {rate:.6f} -> {profile['valuation_currency']}_m"
        converted["applied_lines"] = sorted(converted.get("lines", {}).keys())
        return converted, {"source": "generic_m51_dependency_schedule", "shared_scenario": shared, "applied_lines": converted["applied_lines"]}

    return provider


def _convert_schedule_for_profile(schedule: dict, profile: dict) -> dict:
    converted = copy.deepcopy(schedule)
    rate = float(profile.get("reporting_to_valuation_rate") or 1.0)
    for line in (converted.get("lines") or {}).values():
        for key in ("values", "low_values", "high_values"):
            if key in line:
                line[key] = [float(value) / rate for value in line[key]]
    converted["currency_conversion"] = f"{profile['reporting_currency']}_m / {rate:.6f} -> {profile['valuation_currency']}_m"
    converted["applied_lines"] = sorted((converted.get("lines") or {}).keys())
    return converted


def _run_isolated_factor_valuations(
    *,
    profile: dict,
    cost_cap: dict,
    base_assumptions: list[dict],
    assumptions_fixture: dict,
    evidence_by_id: dict,
    peer_metrics: dict,
    ai_validation: dict,
    horizon: int,
    dependencies: dict,
    base_valuation: dict,
) -> dict:
    """Value isolated single-factor dependency shocks with generic overlays held at zero."""
    impacts = {}
    base_rows = (base_valuation.get("base_forecast") or {}).get("rows") or []
    base_fcff_year1 = float(base_rows[0].get("fcff")) if base_rows else None
    base_value = base_valuation.get("base_value_per_share")
    for factor_id, isolated in sorted((dependencies.get("isolated_factor_simulations") or {}).items()):
        schedule = isolated.get("schedule_reporting_currency") or {}
        lines = schedule.get("lines") or {}
        nonzero_lines = {line: row for line, row in lines.items() if any(abs(float(v)) > 1e-12 for v in (row.get("values") or []))}
        if not nonzero_lines:
            impacts[factor_id] = {
                "factor_id": factor_id,
                "status": "no_nonzero_dependency_schedule_line",
                "affects_valuation": False,
            }
            continue
        converted = _convert_schedule_for_profile(schedule, profile)
        scenario_id = "ISOLATED_FACTOR_SHOCK"

        def provider(_cid: str, scenario_name: str, _horizon: int, _scenario_id=scenario_id, _converted=converted, _factor_id=factor_id) -> tuple[dict | None, dict]:
            if scenario_name == _scenario_id:
                return _converted, {
                    "source": "isolated_dependency_schedule",
                    "shared_scenario": _factor_id,
                    "applied_lines": _converted.get("applied_lines"),
                    "generic_overlay_held_at_zero": True,
                }
            return None, {"source": "base_no_dependency_schedule", "shared_scenario": "baseline"}

        isolated_valuation = _value_company_with_refusal(
            profile,
            cost_cap,
            base_assumptions=base_assumptions,
            assumptions_fixture=assumptions_fixture,
            valuation_assumptions_all={
                "scenarios": {
                    "base": {"description": "Base forecast", "generic_overlay": {}},
                    scenario_id: {"description": isolated.get("description"), "generic_overlay": {}},
                }
            },
            evidence_by_id=evidence_by_id,
            peer_metrics=peer_metrics,
            ai_validation=ai_validation,
            horizon=horizon,
            dependency_schedule_provider=provider,
        )
        if isolated_valuation.get("refused"):
            impacts[factor_id] = {
                "factor_id": factor_id,
                "scenario_id": isolated.get("scenario_id"),
                "description": isolated.get("description"),
                "factor_shocks": isolated.get("factor_shocks"),
                "status": "valuation_refused",
                "refusal_reason": isolated_valuation.get("refusal_reason"),
                "affects_valuation": False,
            }
            continue
        scenario_row = (isolated_valuation.get("scenarios") or {}).get(scenario_id) or {}
        scenario_value = scenario_row.get("value_per_share")
        fcff_year1 = ((scenario_row.get("financial_estimates") or {}).get("fcff") or {}).get("year1")
        simulation = isolated.get("simulation") or {}
        edge_contributions = [
            contribution for contribution in simulation.get("edge_contributions") or [] if any(abs(float(period.get("delta_base", 0.0))) > 1e-12 for period in contribution.get("periods") or [])
        ]
        impacts[factor_id] = {
            "factor_id": factor_id,
            "scenario_id": isolated.get("scenario_id"),
            "description": isolated.get("description"),
            "factor_shocks": isolated.get("factor_shocks"),
            "dependency_edges": edge_contributions,
            "financial_statement_schedule": converted,
            "financial_statement_adjustments_year1": {line: row.get("year1_annual_delta") for line, row in converted.get("lines", {}).items()},
            "forecast_fcff": {
                "base_year1": base_fcff_year1,
                "shocked_year1": fcff_year1,
                "delta_year1": (float(fcff_year1) - base_fcff_year1) if fcff_year1 is not None and base_fcff_year1 is not None else None,
            },
            "intrinsic_value_per_share": {
                "base": base_value,
                "shocked": scenario_value,
                "value_change": (float(scenario_value) - float(base_value)) if scenario_value is not None and base_value is not None else None,
                "pct_change": ((float(scenario_value) / float(base_value) - 1.0) * 100.0) if scenario_value and base_value else None,
            },
            "valuation_scenario_audit": (isolated_valuation.get("scenario_audit") or {}).get(scenario_id),
            "generic_overlay_held_at_zero": True,
            "dependency_only": True,
            "affects_valuation": scenario_value is not None and base_value is not None and abs(float(scenario_value) - float(base_value)) > 1e-12,
            "numerical_path": "shared factor shock -> operating dependency edge -> financial statement adjustment -> forecast FCFF -> intrinsic value",
        }
    return impacts


def _enrich_dependency_lifecycle(dependencies: dict, valuation: dict, isolated_impacts: dict) -> None:
    """Mark valuation transmission only where the actual valuation used dependency schedules."""
    audit = valuation.get("scenario_audit") or {}
    rows = dependencies.get("dependencies") or []
    schedule_map = dependencies.get("scenario_schedules_reporting_currency") or {}
    for row in rows:
        lifecycle = row.setdefault("lifecycle", {})
        applied = []
        for shared_id in lifecycle.get("affects_financial_statements_scenarios") or []:
            scenario_audit = audit.get(shared_id)
            if not scenario_audit:
                continue
            if (scenario_audit.get("dependency_schedule") or {}).get("source") != "generic_m51_dependency_schedule":
                continue
            # With reconciled scenarios both channels may be present. The dependency counts as actually
            # affecting the statements whenever its schedule is material and not suppressed by the
            # overlay; the reconciliation records this explicitly. Only skip when the overlay was
            # authoritative because the researched dependency was negligible (no double counting).
            reconciliation = scenario_audit.get("reconciliation") or {}
            if scenario_audit.get("generic_overlay_applied") and reconciliation.get("dependency_material") is False:
                continue
            schedule_lines = (schedule_map.get(shared_id) or {}).get("lines") or {}
            schedule_line = schedule_lines.get(row.get("financial_line")) or {}
            if not schedule_line and "earnings" in str(row.get("financial_line") or ""):
                schedule_line = schedule_lines.get("net_income") or {}
            if any(abs(float(v)) > 1e-12 for v in (schedule_line.get("values") or [])):
                applied.append(shared_id)
        isolated_applied = []
        for factor_id, impact in isolated_impacts.items():
            if not impact.get("affects_valuation"):
                continue
            if factor_id not in {row.get("cause_id"), row.get("cause_factor_id")}:
                continue
            contributions = impact.get("dependency_edges") or []
            if not any(c.get("edge_id") == row.get("edge_id") for c in contributions):
                continue
            schedule_lines = (impact.get("financial_statement_schedule") or {}).get("lines") or {}
            schedule_line = schedule_lines.get(row.get("financial_line")) or {}
            if not schedule_line and "earnings" in str(row.get("financial_line") or ""):
                schedule_line = schedule_lines.get("net_income") or {}
            if any(abs(float(v)) > 1e-12 for v in (schedule_line.get("values") or [])):
                isolated_applied.append(factor_id)
        lifecycle["affects_valuation"] = bool(applied or isolated_applied)
        lifecycle["affects_valuation_scenarios"] = sorted(applied)
        lifecycle["affects_valuation_isolated_factor_ids"] = sorted(isolated_applied)
        lifecycle["affects_valuation_basis"] = (
            "actual valuation scenario audit confirms dependency schedule applied with generic overlay disabled"
            if (applied or isolated_applied)
            else "no valuation scenario used this edge's dependency schedule; generic overlays are not counted as dependency transmission"
        )
    coverage = dependencies.setdefault("coverage", {})
    coverage["dependencies_affecting_valuation"] = sum(1 for row in rows if (row.get("lifecycle") or {}).get("affects_valuation"))
    coverage["compiled_active_quantitative_affecting_financial_statements"] = sum(
        1 for row in rows if (row.get("lifecycle") or {}).get("compiled_active") and (row.get("lifecycle") or {}).get("quantified") and (row.get("lifecycle") or {}).get("affects_financial_statements")
    )
    coverage["compiled_active_quantitative_affecting_valuation"] = sum(
        1 for row in rows if (row.get("lifecycle") or {}).get("compiled_active") and (row.get("lifecycle") or {}).get("quantified") and (row.get("lifecycle") or {}).get("affects_valuation")
    )


def _acquire_guidance_release_evidence(
    *,
    identity: dict,
    financial_package: dict,
    acquisition: dict,
    http: CachedHttpClient,
    as_of: datetime,
    company_id: str,
    existing_evidence_ids: set[str],
) -> tuple[dict, int, str | None]:
    """Merge bounded, point-in-time SEC earnings-release guidance evidence into acquisition evidence."""
    try:
        from ..redflags.promise_ledger import acquire_guidance_evidence  # pylint: disable=import-outside-toplevel

        result = acquire_guidance_evidence(
            identity["cik"],
            http_client=http,
            as_of=as_of.date().isoformat(),
            max_releases=12,
            max_documents=30,
            company_id=company_id,
            metrics_series=_guidance_metrics_series(financial_package["company_inputs"].get("history") or []),
            currency=financial_package.get("reporting_currency"),
        )
    except (ProviderError, ValidationError, KeyError, TypeError, ValueError, OSError) as exc:
        return {}, 0, f"{type(exc).__name__}: {exc}"
    added = 0
    for record in result.get("evidence") or []:
        record_id = str(record.get("evidence_id") or "")
        if record_id and record_id not in existing_evidence_ids:
            acquisition["evidence"].append(record)
            existing_evidence_ids.add(record_id)
            added += 1
    return result, added, None


def _with_analysis_scope(run):
    """Bind point-in-time cache state and measure this issuer, not the batch."""

    @wraps(run)
    def scoped(ticker, *, as_of=None, ai_client=None, **kwargs):
        started = time.monotonic()
        as_of = (as_of or datetime.now(UTC)).astimezone(UTC)
        scope = ai_client.analysis_cutoff(as_of.isoformat()) if isinstance(ai_client, OpenAIClient) else contextlib.nullcontext()
        with scope:
            result = run(ticker, as_of=as_of, ai_client=ai_client, **kwargs)
        result["runtime_seconds"] = round(time.monotonic() - started, 6)
        return result

    return scoped


@_with_analysis_scope
def analyze_ticker(  # pylint: disable=too-many-locals,too-many-statements,too-many-branches
    ticker: str,
    *,
    exchange: str | None = None,
    as_of: datetime | None = None,
    reporting_currency: str | None = None,
    research_depth: str = "standard",
    budget_eur: float = 5.0,
    refresh: bool = False,
    cache_dir: Path | None = None,
    ai_client: OpenAIClient | None = None,
    fixtures: Path | None = None,
    stability_runs: int = 0,
    stability_budget_eur: float = 0.75,
    horizon: int | None = None,
    event_scenarios: list[dict] | None = None,
    event_cache_dir: Path | None = None,
) -> dict:
    """Run the unified generic research-to-valuation pipeline for one ticker."""
    load_dotenv()
    ticker = str(ticker or "").strip().upper()
    if not ticker:
        raise ValidationError("ticker is required")
    as_of = (as_of or datetime.now(UTC)).astimezone(UTC)
    if as_of.tzinfo is None:
        raise ValidationError("as_of requires an explicit timezone")
    depth = (research_depth or "standard").lower()
    if depth not in DEPTH_HORIZONS:
        raise ValidationError("research_depth must be quick, standard or deep")
    # Research depth must not mechanically set the forecast horizon (spec 7.2G §E3). The horizon is a
    # function of the business's reinvestment/growth durability, established after financials load;
    # an explicit override is honoured; otherwise a depth-independent base is used until then.
    horizon_override = bool(horizon)
    horizon = int(horizon) if horizon else 5
    fixtures = fixtures or fixtures_dir()
    cache_root = Path(cache_dir) if cache_dir else Path(tempfile.mkdtemp(prefix=f"invest_analyze_{ticker.lower()}_"))
    if refresh:
        cache_root = Path(tempfile.mkdtemp(prefix=f"invest_refresh_{ticker.lower()}_"))
    cache_root.mkdir(parents=True, exist_ok=True)
    pre_existing = [str(path.relative_to(cache_root)) for path in cache_root.rglob("*") if path.is_file()]
    http = CachedHttpClient(cache_dir=cache_root, user_agent=sec_user_agent(), min_interval_seconds=0.12)
    reference = _market_reference(http)
    local_ai = ai_client is None
    if local_ai:
        ai_client = OpenAIClient(budget_eur=budget_eur, http=http, cache_dir=cache_root / "_ai_cache")
        ai_client.as_of_cutoff = as_of.isoformat()
    ai_before = ai_client.usage_summary()
    interventions = []
    progress.step("1/19 identity and market profile")
    # 1. Identity and market profile (price routed through every configured provider, never fatal).
    identity = resolve_unseen_company(http, ticker)
    company_id = ticker.lower()
    market = _profile_snapshot(ticker, http, identity, as_of, exchange=exchange)
    if exchange:
        market["requested_exchange"] = exchange
    if (market.get("beta_detail") or {}).get("status") == "computed_short_window_provider_limited":
        interventions.append(
            "beta_fallback_warning: daily short-window beta used because a provider beta/monthly regression was unavailable; beta is lower-confidence and should be sensitivity-tested"
        )
    if market["price_currency"] != str(reporting_currency or market["price_currency"]):
        # reporting_currency is an override for SEC facts, not market price; keep listing currency for valuation.
        pass
    price_available = market.get("price") is not None
    price_refusal_reason = None
    if not price_available:
        price_refusal_reason = market.get("price_unavailable_reason") or "no market-data provider returned a listing price"
        interventions.append(f"price_unavailable:{price_refusal_reason}")
    point_in_time_status = "quotes_within_requested_cutoff"
    if market.get("retrieved_at"):
        try:
            if datetime.fromisoformat(str(market["retrieved_at"])) > as_of:
                point_in_time_status = "quote_retrieved_after_requested_cutoff"
        except ValueError:
            point_in_time_status = "quote_timestamp_unparseable"
    progress.step("2/19 financial statements, reconciliation and claims")
    # 2. Financial statements, intermediate results, reconciliation, FX/ADS and claim gaps.
    financial_package = acquire_financial_package(
        ticker=ticker,
        cik=identity["cik"],
        identity_name=identity["name"],
        market=market,
        http=http,
        as_of=as_of,
        exchange=exchange,
        reporting_currency_override=reporting_currency,
        refresh=refresh,
        allow_fmp=bool(market.get("fmp_available", True)),
        reference=reference,
    )
    # Equibles structured enrichment fills missing canonical facts/history before reconciliation and
    # claim assessment; authoritative SEC observations are never overwritten.
    equibles_package_enrichment = enrich_equibles_package(
        financial_package,
        ticker=ticker,
        http=http,
        as_of=as_of,
    )
    if equibles_package_enrichment.get("status") == "available":
        _eq_merge = equibles_package_enrichment.get("merge") or {}
        interventions.append(
            f"equibles_financial_facts:accepted={len(_eq_merge.get('accepted_actuals') or [])},"
            f"corroborated={len(_eq_merge.get('corroborated_actuals') or [])},"
            f"conflicts={len(_eq_merge.get('conflicting_actuals') or [])}"
        )
    # Equibles evidence acquisition uses the shared HTTP cache/quota and runs before financial
    # claim assessment and segment/peer/classification consumption, so period-statement gap
    # fills, reconciled segments and KPI observations reach production models.
    equibles_document = {
        "identity": {**identity, "ticker": ticker, "exchange": exchange or market.get("exchange"), "reporting_currency": financial_package.get("reporting_currency")},
        "as_of": as_of.isoformat() if hasattr(as_of, "isoformat") else str(as_of),
        "financial_package": financial_package,
    }
    equibles_evidence_result = acquire_equibles_evidence(
        document=equibles_document,
        identity={**identity, "ticker": ticker, "slug": company_id},
        http=http,
        ticker=ticker,
        as_of=as_of,
        depth=depth,
    )
    _equibles_evidence_records = list(equibles_evidence_result.get("evidence") or [])
    if _equibles_evidence_records:
        interventions.append(f"equibles_evidence_records:{len(_equibles_evidence_records)}")
    # Production integration: newly acquired packages receive the same shared recovery,
    # non-circular reconciliation, capital-claim assessment and completeness preparation as
    # cached portfolio research (no duplicate developer-only implementation). This runs after
    # Equibles facts/statement gap fills so claims reflect the reconciled evidence pool.
    _store = getattr(http, "store", None)
    _cache_root = getattr(_store, "directory", None) or Path(".cache/invest/analyze")
    _prepared_document, _evidence_assessment = prepare_financial_package_evidence(
        {
            "identity": {**identity, "ticker": ticker, "exchange": exchange or market.get("exchange"), "reporting_currency": reporting_currency},
            "as_of": as_of.isoformat() if hasattr(as_of, "isoformat") else str(as_of),
            "financial_package": financial_package,
        },
        package=financial_package,
        cache_root=_cache_root,
        as_of=as_of,
        ai_client=ai_client if depth in {"standard", "deep"} and not offline_mode_requested() else None,
    )
    financial_package = _prepared_document["financial_package"]
    financial_package["financial_evidence_assessment"] = _evidence_assessment
    fq = financial_package["financial_data_quality"]
    reporting_currency_fp = str(financial_package.get("reporting_currency") or "").upper()
    price_currency_fp = str(market.get("price_currency") or "").upper()
    if fq["fx_translation"]["status"] != "verified" and (not reporting_currency_fp or reporting_currency_fp != price_currency_fp):
        raise ValidationError(f"{ticker}: FX translation unavailable")
    ads = financial_package["ads_ratio"]
    preliminary_translation = assess_translation_treatment(
        identity={**identity, "ticker": ticker, "exchange": exchange or market.get("exchange")},
        market=market,
        financial_package=financial_package,
        valuation={"currency": market.get("price_currency")},
        profile={"valuation_currency": market.get("price_currency")},
    )
    if preliminary_translation.get("blocking"):
        interventions.append("translation_unverified:" + str(preliminary_translation.get("reason") or "unknown"))
    if not market.get("market_cap") and price_available:
        actuals_for_cap = financial_package["company_inputs"]["actuals"]
        raw_sec_shares = actuals_for_cap.get("shares_outstanding") or actuals_for_cap.get("diluted_shares")
        share_ratio = preliminary_translation.get("share_ratio") or {}
        if raw_sec_shares and share_ratio.get("verified") and share_ratio.get("ratio"):
            market["market_cap"] = float(market["price"]) * (float(raw_sec_shares) / float(share_ratio["ratio"]))
            market["market_cap_source"] = f"{market.get('market_data_provider') or 'market'} price x SEC share count / {'ADS ratio' if share_ratio.get('required') else 'ordinary share ratio'}"
            interventions.append("market_cap_fallback: provider profile market cap unavailable; computed from listing price and SEC shares/ADS ratio")
        elif raw_sec_shares and preliminary_translation.get("blocking"):
            interventions.append("market_cap_fallback_refused:" + str(preliminary_translation.get("reason") or "translation_unverified"))
    # Compute historical growth early for peer size/growth basket selection and economic validation.
    history_rows = financial_package["company_inputs"].get("history", [])
    revs = [(float(r["metrics"]["revenue"]), str(r["period_end"])) for r in history_rows if (r.get("metrics") or {}).get("revenue")]
    if len(revs) >= 2 and revs[0][0] > 0:
        years = max(1, int(revs[-1][1][:4]) - int(revs[0][1][:4]))
        financial_package["financial_data_quality"]["history_cagr"] = (revs[-1][0] / revs[0][0]) ** (1 / years) - 1
    if not horizon_override:
        horizon = _measured_horizon(
            financial_package["financial_data_quality"].get("history_cagr"),
            financial_package["company_inputs"].get("actuals") or {},
        )
        interventions.append(f"horizon_from_business_economics:{horizon}y (independent of research depth)")
    progress.step("3/19 segments and geography")
    # 2b. Sourced segment revenue and geography from inline XBRL, before peers/classification so
    # economic peer discovery and classification consume real reported segment structure.
    _inline_segment_map = _inline_segment_financials(financial_package)
    _inline_seg_selected = _select_inline_group(financial_package.get("segment_financials") or [], "segment")
    _inline_seg_reconciled = bool(_inline_seg_selected and ((_inline_seg_selected["group"].get("reconciliation") or {}).get("status") == "reconciled"))
    if _inline_segment_map and not _inline_seg_reconciled:
        interventions.append("inline_xbrl_segments_unreconciled:not_used_for_sotp")
        _inline_segment_map = {}
    _inline_geo_rows = _inline_geography_rows(financial_package)
    _inline_geo_selected = _select_inline_group(financial_package.get("geography_revenue") or [], "geography")
    _inline_geo_reconciled = bool(_inline_geo_selected and ((_inline_geo_selected["group"].get("reconciliation") or {}).get("status") == "reconciled"))
    if _inline_geo_rows and not _inline_geo_reconciled:
        interventions.append("inline_xbrl_geography_unreconciled:not_used_for_exposure_shares")
        _inline_geo_rows = []
    elif _inline_geo_rows:
        interventions.append(f"inline_xbrl_geography:{len(_inline_geo_rows)} geographies")
    if _inline_segment_map:
        market["segment_financials"] = {name: {"revenue": row.get("revenue")} for name, row in _inline_segment_map.items()}
        interventions.append(f"inline_xbrl_segments:{len(_inline_segment_map)} segments")
    _fp_actuals = financial_package["company_inputs"]["actuals"]
    _fp_revenue = float(_fp_actuals.get("revenue") or 0.0)
    _peer_operating_margin = (float(_fp_actuals.get("operating_income")) / _fp_revenue) if _fp_revenue and _fp_actuals.get("operating_income") is not None else None
    if _fp_actuals.get("gross_profit") is not None and _fp_revenue:
        _peer_gross_margin = float(_fp_actuals.get("gross_profit")) / _fp_revenue
    elif _fp_actuals.get("cogs") is not None and _fp_revenue:
        _peer_gross_margin = (_fp_revenue - float(_fp_actuals.get("cogs"))) / _fp_revenue
    else:
        _peer_gross_margin = None
    _peer_fcf_margin = (
        ((float(_fp_actuals.get("operating_cash_flow")) - float(_fp_actuals.get("capex") or 0.0)) / _fp_revenue) if _fp_revenue and _fp_actuals.get("operating_cash_flow") is not None else None
    )

    progress.step("4/19 peer discovery and beta estimation")
    # 3. Automatic peer discovery (independent of multiples).
    sec = SecEdgarClient(http)
    submissions, _ = sec.fetch_submissions(identity["cik"])
    peers = discover_peers(
        ticker=ticker,
        cik=identity["cik"],
        company_name=identity["name"],
        submissions=submissions,
        subject_market=market,
        subject_valuation_currency=market["price_currency"],
        subject_annual_report_date=(fq.get("annual_report_date") if isinstance(fq.get("annual_report_date"), str) else str(fq.get("annual_report_date"))),
        subject_accounting_standard=(financial_package["company_inputs"]["actuals"].get("reporting_standard")),
        subject_profile=market,
        http=http,
        as_of=as_of,
        subject_revenue_m=(float(financial_package["company_inputs"]["actuals"].get("revenue") or 0.0) / float(financial_package["fx_translation"].get("reporting_per_valuation") or 1.0)),
        subject_revenue_cagr=financial_package["financial_data_quality"].get("history_cagr"),
        subject_capex_pct_revenue=(
            float(financial_package["company_inputs"]["actuals"].get("capex") or 0.0) / float(financial_package["company_inputs"]["actuals"].get("revenue") or 1.0)
            if financial_package["company_inputs"]["actuals"].get("revenue")
            else None
        ),
        subject_operating_margin=_peer_operating_margin,
        subject_gross_margin=_peer_gross_margin,
        subject_fcf_margin=_peer_fcf_margin,
        subject_segments=list(_inline_segment_map) if _inline_segment_map else None,
    )
    robust_beta = estimate_robust_beta(
        ticker,
        peers=peers,
        http=http,
        as_of=as_of,
        market=market,
    )
    if robust_beta.get("selected_own_beta") is not None:
        prior_beta = market.get("beta")
        prior_beta_detail = market.get("beta_detail") or {}
        if prior_beta_detail.get("status") == "computed_short_window_provider_limited":
            market["raw_short_window_beta"] = prior_beta
        market["beta"] = robust_beta["selected_own_beta"]
        market["beta_detail"] = robust_beta["company_beta_detail"]
        market["beta_provenance"] = {
            "selection_basis": robust_beta.get("selection_basis"),
            "uncertainty_range": robust_beta.get("uncertainty_range"),
            "reliability": robust_beta.get("reliability"),
            "warnings": robust_beta.get("warnings"),
        }
        interventions.append(f"beta_estimation:{robust_beta.get('selection_basis')}")
    for peer_row in robust_beta.get("peer_betas") or []:
        ticker_key = peer_row.get("peer")
        metric_row = (peers.get("peer_metrics") or {}).get(ticker_key)
        if metric_row is not None and peer_row.get("beta") is not None:
            metric_row["beta"] = peer_row["beta"]
            metric_row["beta_source"] = "Yahoo Finance monthly adjusted close vs SPY (5y)"
            metric_row["beta_detail"] = peer_row
    progress.step("5/19 public evidence acquisition")
    # 4. Initial public evidence acquisition.
    acquisition = run_initial_acquisition(
        company_id=company_id,
        identity={**identity, "ticker": ticker},
        financial_package=financial_package,
        peers=peers,
        market=market,
        http=http,
        as_of=as_of,
        depth=depth,
        fixtures=fixtures,
    )
    if _equibles_evidence_records:
        _existing_equibles_ids = {record.get("evidence_id") for record in acquisition.get("evidence") or []}
        acquisition.setdefault("evidence", []).extend(record for record in _equibles_evidence_records if record.get("evidence_id") not in _existing_equibles_ids)
    progress.step("6/19 disclosed sensitivities and guidance evidence")
    # 4b. Directly disclosed quantitative sensitivities from the annual filing (generic extraction).
    disclosed_sensitivities = extract_disclosed_sensitivities(SecEdgarClient(http), financial_package["company_inputs"].get("annual_filing"))
    for idx, sensitivity in enumerate(disclosed_sensitivities.get("sensitivities") or []):
        evidence_id = f"DISCLOSED_SENS_{company_id}_{idx}"
        sensitivity["evidence_id"] = evidence_id
        acquisition["evidence"].append(
            {
                "evidence_id": evidence_id,
                "company_id": company_id,
                "kind": "disclosed_sensitivity_excerpt",
                "provider": "sec_edgar_filing",
                "title": f"Disclosed {sensitivity.get('benchmark')} {sensitivity.get('tax_basis')} earnings sensitivity",
                "text": sensitivity.get("quote"),
                "url": sensitivity.get("source_url") or (financial_package["company_inputs"].get("annual_filing") or {}).get("source_url"),
                "metadata": {
                    "benchmark": sensitivity.get("benchmark"),
                    "period_year": sensitivity.get("period_year"),
                    "tax_basis": sensitivity.get("tax_basis"),
                    "scope": sensitivity.get("scope"),
                    "exclusions": sensitivity.get("exclusions"),
                    "sensitivity_per_unit_m": sensitivity.get("sensitivity_per_unit_m"),
                    "financial_metric": sensitivity.get("financial_metric"),
                    "limitations": sensitivity.get("limitations"),
                },
            }
        )
    # 4c. Append normalized point-in-time inline-XBRL facts/evidence (accounting, segments, geography,
    # operating KPIs) to the shared evidence store used by dependencies, classification, guidance and research.
    _existing_evidence_ids = {str(row.get("evidence_id")) for row in acquisition.setdefault("evidence", []) if isinstance(row, dict)}
    _xbrl_evidence_added = 0
    for record in financial_package.get("xbrl_evidence") or []:
        if not isinstance(record, dict):
            continue
        record_id = str(record.get("evidence_id") or "")
        if not record_id or record_id in _existing_evidence_ids:
            continue
        acquisition["evidence"].append(record)
        _existing_evidence_ids.add(record_id)
        _xbrl_evidence_added += 1
    if _xbrl_evidence_added:
        interventions.append(f"inline_xbrl_evidence:{_xbrl_evidence_added} records")
    # 4d. Free SEC earnings-release guidance evidence (8-K Item 2.02 / 6-K) merged into the shared
    # evidence store. Uses the same bounded acquisition/ledger parser as isolated dev stages and
    # respects point-in-time cutoffs and the offline cache guard.
    if offline_mode_requested():
        # Offline replay must not attempt SEC release requests. Existing evidence is used as-is;
        # persisted live analyses retain their acquired guidance evidence/documents.
        financial_package["guidance_acquisition"] = {
            "diagnostics": {"skipped": "offline_mode"},
            "limitations": ["guidance release acquisition skipped in offline replay; cached evidence only"],
            "evidence_merged": 0,
        }
    else:
        _guidance_acq, _guidance_added, _guidance_error = _acquire_guidance_release_evidence(
            identity=identity,
            financial_package=financial_package,
            acquisition=acquisition,
            http=http,
            as_of=as_of,
            company_id=company_id,
            existing_evidence_ids=_existing_evidence_ids,
        )
        if _guidance_error:
            financial_package["guidance_acquisition"] = {
                "diagnostics": {},
                "limitations": [f"guidance release acquisition unavailable: {_guidance_error}"],
                "evidence_merged": 0,
            }
            interventions.append(f"guidance_release_acquisition_unavailable:{_guidance_error.split(':', 1)[0]}")
        else:
            financial_package["guidance_acquisition"] = {
                "diagnostics": _guidance_acq.get("diagnostics") or {},
                "limitations": _guidance_acq.get("limitations") or [],
                "evidence_merged": _guidance_added,
            }
            if _guidance_added:
                interventions.append(f"guidance_release_evidence:{_guidance_added}")

    progress.step("7/19 recursive dependency research")
    # 5. Recursive dependency research (M5.1 planner + deterministic estimator + shared scenarios).
    dependencies = run_generic_dependency_research(
        company_id=company_id,
        identity={**identity, "ticker": ticker},
        financial_package=financial_package,
        acquisition=acquisition,
        market=market,
        ai_client=ai_client,
        as_of=as_of,
        depth=depth,
        fixtures=fixtures,
        horizon_quarters=4,
        valuation_horizon=horizon,
        disclosed_sensitivities=disclosed_sensitivities,
    )
    evidence = acquisition["evidence"]
    evidence_by_id = {record["evidence_id"]: record for record in evidence}
    progress.step("8/19 company research and operating intelligence")
    # 6. Company research (business, management, guidance, red flags, news, geopolitical, sector).
    # Temporary profile for research/fallback (full profile built after we have fallback).
    company_for_profile = {
        "company_id": company_id,
        "ticker": ticker,
        "entity_name": identity["name"],
        "reporting_currency": financial_package["reporting_currency"],
        "valuation_currency": market["price_currency"],
        "fx_translation": {"reporting_per_valuation": financial_package["fx_translation"]["reporting_per_valuation"]},
        "share_ratio": (preliminary_translation.get("share_ratio") or {}).get("ratio") or ads["ratio"],
        "share_ratio_basis": (preliminary_translation.get("share_ratio") or {}).get("basis"),
        "actuals": financial_package["company_inputs"]["actuals"],
        "market": market,
        "annual_filing": financial_package["company_inputs"]["annual_filing"],
        "notes": "Unified generic analysis input acquired dynamically; demo fixtures are not used.",
        "derived_notes": [],
    }
    incomes = float(financial_package["company_inputs"]["actuals"].get("revenue") or 0.0)
    op_income = float(financial_package["company_inputs"]["actuals"].get("operating_income") or 0.0)
    classification = classify_company(ai_client, evidence, market, available_templates=_available_template_ids())
    archetype = classification.archetype
    # Classification consistency (review R8): the open-vocabulary classify_company sector is authoritative
    # for sector-dependent analysis (conditions selection, red-flag industry scopes, peers) so a SIC-derived
    # label and the classified sector cannot diverge. The original SIC-derived label is preserved.
    _classified_sector = str(getattr(classification, "sector", "") or "").strip()
    if _classified_sector and _classified_sector.lower() not in {"", "unknown"}:
        market["sic_sector"] = market.get("sector")
        market["sector"] = _classified_sector
        market["sector_source"] = "classify_company"
    # Classification reconciliation (7.2G Objective 1): surface confidence, ambiguity, secondary
    # businesses and sourced segment revenue so downstream conditions/reporting and any real SOTP can
    # consume them, and so ambiguity is disclosed rather than a forced single label.
    _classification_confidence = float(getattr(classification, "confidence", 0.0) or 0.0)
    _classification_ambiguity = getattr(classification, "ambiguity", None)
    _secondary_archetypes = list(getattr(classification, "secondary_archetypes", []) or [])
    market["classification_confidence"] = _classification_confidence
    market["classification_ambiguity"] = _classification_ambiguity
    market["secondary_archetypes"] = _secondary_archetypes
    if _classification_ambiguity and _classification_ambiguity.get("status") == "material_conflict":
        interventions.append("classification_ambiguity:" + "/".join(_classification_ambiguity.get("competing_archetypes") or [""]))
    specialized_archetype = _is_specialized_archetype(str(getattr(classification, "canonical_archetype", "") or "")) or _is_specialized_archetype(archetype)
    if not specialized_archetype and (incomes <= 0 or op_income <= 0):
        raise ValidationError(
            f"{ticker}: generic analyze requires positive historical revenue and operating income; loss-making turnaround path is refused without explicit financing/turnaround evidence"
        )
    # Build initial profile with dummy fallback to support claims/currency conversion.
    preliminary_fallback = _fallback_assumptions(history_rows, financial_package["company_inputs"]["actuals"], horizon)
    preliminary_fallback["archetype"] = archetype
    cap_data = _load_cap_data(fixtures)
    profile, claims_refusal = _build_profile_with_deferred_claim_refusal(
        company_for_profile,
        preliminary_fallback,
        cap_data,
        company_id=company_id,
        ticker=ticker,
        reference=reference,
        as_of=as_of,
    )
    if claims_refusal:
        interventions.append("valuation_inputs_refused:" + claims_refusal)
    profile["classification"] = classification.to_dict()
    # WP3 canonical-first routing: expose the taxonomy-valid canonical archetype top-level so
    # the valuation engine never has to fall back to free-text description tokens.
    _classification_dict = classification.to_dict()
    _canonical_archetype = getattr(classification, "canonical_archetype", None) or (_classification_dict.get("canonical_archetype") if isinstance(_classification_dict, dict) else None)
    if _canonical_archetype:
        profile["canonical_archetype"] = str(_canonical_archetype)
    # Sourced segment revenue (when classification reconciled a multi-business issuer) so
    # _segment_decision can deconsolidate instead of always returning "single_business".
    _segment_financials = {
        str(row["name"]): {"revenue": row.get("revenue"), "ebitda": row.get("ebitda")}
        for row in (getattr(classification, "segment_classifications", []) or [])
        if isinstance(row, dict) and row.get("name") and row.get("revenue") is not None
    }
    # Merge inline-XBRL segment revenue where classification has no sourced amount (or same name).
    for _name, _entry in _inline_segment_map.items():
        if _name not in _segment_financials:
            _segment_financials[_name] = {"revenue": _entry.get("revenue"), "source": _entry.get("source"), "period_end": _entry.get("period_end")}
        elif _segment_financials[_name].get("revenue") is None:
            _segment_financials[_name]["revenue"] = _entry.get("revenue")
            _segment_financials[_name].setdefault("source", _entry.get("source"))
    if _segment_financials:
        profile["segment_financials"] = _segment_financials
    if _inline_segment_map:
        _fx_rate = float(financial_package.get("fx_translation", {}).get("reporting_per_valuation") or 1.0)
        _inline_ref = _inline_seg_selected["group"].get("consolidated_revenue_m") if _inline_seg_selected else None
        if _inline_ref is not None:
            profile["segment_consolidated_revenue"] = float(_inline_ref) / _fx_rate
            profile["segment_financials_consolidated_source"] = "inline_xbrl_reported_consolidated_revenue"
        else:
            _inline_seg_total = sum(float(row.get("revenue") or 0.0) for row in _inline_segment_map.values())
            if _inline_seg_total > 0:
                profile["segment_consolidated_revenue"] = _inline_seg_total
                profile["segment_financials_consolidated_source"] = "inline_xbrl_reconciled_member_sum"
        _first_seg = next(iter(_inline_segment_map.values()))
        profile["segment_financials_period_end"] = _first_seg.get("period_end")
        _annual_report_date = str((financial_package.get("company_inputs", {}).get("annual_filing") or {}).get("report_date") or "")
        profile["segment_financials_period_aligned"] = bool(_annual_report_date and str(_first_seg.get("period_end") or "")[:10] == _annual_report_date[:10])
    profile["segment_financials_detail"] = financial_package.get("segment_financials") or []
    profile["geography_revenue"] = financial_package.get("geography_revenue") or []
    segmentation = _segment_decision(classification, profile)
    profile["segmentation"] = segmentation
    if segmentation.get("approach") == "consolidated" and segmentation.get("reason") == "insufficient_segment_evidence":
        interventions.append("segmentation_deconsolidated:multi_business_without_sourced_segment_revenue")
    if specialized_archetype:
        profile["require_specialized"] = True
        profile["specialized_inputs"] = _acquire_specialized_inputs(archetype, profile, financial_package)
        interventions.append(f"specialized_routing:{archetype}")
    # Acquire within the loop before company research consumes the evidence.
    loop_identity = {**identity, "company_id": company_id, "ticker": ticker}
    _inline_geo_period = next((row.get("period") for row in _inline_geo_rows if row.get("period")), None)
    _inline_geo_group = _inline_geo_selected["group"] if (_inline_geo_rows and _inline_geo_selected) else {}
    _inline_geo_ref = _inline_geo_group.get("consolidated_revenue_m")
    _inline_geo_revenue = float(_inline_geo_ref) if _inline_geo_ref is not None else sum(float(row.get("revenue") or 0.0) for row in _inline_geo_rows if row.get("metric") == "revenue")
    _annual_report_date = str((financial_package.get("company_inputs", {}).get("annual_filing") or {}).get("report_date") or "")
    _inline_geo_group_end = str(_inline_geo_group.get("period_end") or "")
    geo_segments = {
        "segments": [*(classification.to_dict().get("segment_classifications") or []), *_inline_geo_rows],
        "period": _inline_geo_period or _geo_period(financial_package),
        "consolidated_revenue": _inline_geo_revenue if _inline_geo_rows and _inline_geo_revenue > 0 else financial_package["company_inputs"]["actuals"].get("revenue"),
        "total_assets": financial_package["company_inputs"]["actuals"].get("total_assets"),
        "period_aligned_to_geography": bool(_inline_geo_rows and _annual_report_date and _inline_geo_group_end[:10] == _annual_report_date[:10]),
    }
    initial_geo = investigate_geopolitical_exposure(
        identity=loop_identity, classification=classification.to_dict(), segments=geo_segments, evidence=evidence, conditions=acquisition["conditions_report"], as_of=as_of
    )
    recent_news = [
        row
        for row in evidence
        if row.get("kind") == "news_headline" and (published := _news_date((row.get("metadata") or {}).get("published") or row.get("published"))) and as_of - timedelta(days=90) <= published <= as_of
    ]
    initial_news = assess_news_evidence(items=_news_items_from_evidence(recent_news, company_id), identity=loop_identity, as_of=as_of)
    initial_guidance = build_structured_guidance(
        {"evidence": evidence, "financial_package": financial_package}, as_of=as_of.isoformat(), currency=financial_package.get("reporting_currency"), subject_id=company_id
    )
    annual_filing_date = str(((financial_package.get("company_inputs") or {}).get("annual_filing") or {}).get("filing_date") or "")[:10]
    release_evidence = []
    for record in evidence:
        metadata = record.get("metadata") or {}
        form = str(metadata.get("form") or "")
        available = str(record.get("available_at") or record.get("published") or "")[:10]
        if (  # pylint: disable=too-many-boolean-expressions
            (record.get("kind") == "earnings_release_excerpt" or (record.get("kind") == "filing_excerpt" and form in {"8-K", "6-K"}))
            and available
            and (not annual_filing_date or available >= annual_filing_date)
        ):
            release_evidence.append(record)
    initial_guidance["coverage_complete"] = bool(release_evidence)
    initial_guidance["coverage_gap_reason"] = None if release_evidence else "no_post_annual_earnings_release_guidance_evidence"
    if depth in {"standard", "deep"} and ai_client is not None and not offline_mode_requested():
        guidance_targets, _revision = derive_guidance_targets(evidence, initial_guidance, subject_id=company_id, as_of=as_of)
        if guidance_targets:
            initial_guidance["coverage_complete"] = False
            initial_guidance["coverage_gap_reason"] = "primary_disclosure_may_contain_unparsed_guidance"
    loop_state = {
        "company_id": company_id,
        "classification": classification.to_dict(),
        "guidance": initial_guidance,
        "peers": peers,
        "dependencies": dependencies,
        "operating_drivers": extract_operating_drivers(
            classification=classification.to_dict(), segment_financials=profile.get("segment_financials") or {}, evidence=evidence, as_of=as_of, subject_id=company_id
        ),
        "segmentation": segmentation,
        "geopolitical": {
            "assessment": initial_geo,
            "risk_evidence": (initial_geo.get("narrative_links") or {}).get("risk_evidence") or [],
            "decision_blocker": bool(initial_geo.get("exposures")) or not (initial_geo.get("coverage") or {}).get("revenue_geography_known"),
        },
        "news": {**initial_news, "items": [event for event in initial_news["events"] if event.get("verdict") not in {"irrelevant", "stale"}]},
    }
    research_loop_artifact = _run_r9_research_loop(
        depth=depth,
        state=loop_state,
        as_of=as_of,
        acquisition=acquisition,
        http=http,
        identity=loop_identity,
        market=market,
        financial_package=financial_package,
        geo_segments=geo_segments,
        conditions=acquisition["conditions_report"],
        profile=profile,
        classification=classification,
        history_rows=history_rows,
        ai_client=ai_client,
    )
    evidence = acquisition.get("evidence") or []
    evidence_by_id = {record["evidence_id"]: record for record in evidence}
    # 7. Company research using M4 roles and deterministic helpers.
    research = build_company_research(
        profile=profile,
        company_inputs=financial_package["company_inputs"],
        history=history_rows,
        evidence=evidence,
        conditions_report=acquisition["conditions_report"],
        market=market,
        peers=peers,
        financial_data_quality=financial_package["financial_data_quality"],
        ai_client=ai_client,
        research_depth=depth,
        as_of=as_of,
    )
    # Industry accounting bridge (Package I): content/intangible investment must reach the FCFF base and
    # residual uncertainty must be disclosed, not merely warned. Applied before valuation so the forecast,
    # reinvestment, cash flows and intrinsic value all reflect it.
    accounting_bridge = assess_accounting_bridge(profile, research.get("business_model"))
    _pre_bridge_actuals = dict(profile["actuals"])
    if not accounting_bridge.get("applies_to_forecast") and accounting_bridge.get("limitation"):
        interventions.append(f"accounting_bridge_limitation:{accounting_bridge['archetype']}")
    progress.step("9/19 geopolitical, news and operating drivers")
    # 7b. R9 structured company-specific geopolitical exposure, news evidence assessment and
    # business-specific operating drivers. Deterministic, evidence-linked, refusal-honest.
    geopolitical_exposure = investigate_geopolitical_exposure(
        identity={**identity, "company_id": company_id, "ticker": ticker},
        classification=classification.to_dict(),
        segments=geo_segments,
        evidence=evidence,
        conditions=acquisition["conditions_report"],
        as_of=as_of,
    )
    profile["geopolitical_exposure"] = geopolitical_exposure
    research["geopolitical_exposure_assessment"] = geopolitical_exposure
    news_assessment = assess_news_evidence(
        items=_news_items_from_evidence(evidence, company_id),
        identity={**identity, "company_id": company_id, "ticker": ticker},
        as_of=as_of,
        primary_evidence=_news_primary_evidence(evidence),
    )
    for limitation in (loop_state.get("news") or {}).get("limitations") or []:
        if limitation not in news_assessment["limitations"]:
            news_assessment["limitations"].append(limitation)
    if isinstance(research.get("news_and_material_developments"), dict):
        research["news_and_material_developments"]["evidence_assessment"] = news_assessment
    # Shared production operating intelligence: cached primary-document operating history,
    # frozen guidance-blind independent forecast and capital-allocation intelligence. The same
    # production functions are used by isolated dev stages (no dev-only parallel implementation).
    from .operating_acquisition import acquire_cached_operating_evidence  # pylint: disable=import-outside-toplevel
    from .operating_intelligence import (  # pylint: disable=import-outside-toplevel
        build_operating_intelligence,
        reconcile_independent_with_guidance,
        select_final_forecast_driver,
    )

    _operating_document = {
        "financial_package": financial_package,
        "profile": profile,
        "identity": {**identity, "ticker": ticker, "reporting_currency": financial_package.get("reporting_currency")},
        "ticker": ticker,
        "as_of": as_of.isoformat(),
        "equibles": equibles_document.get("equibles"),
    }
    operating_intelligence = build_operating_intelligence(
        _operating_document,
        cache_dir=cache_root,
        as_of=as_of.isoformat(),
        ticker=company_id,
        horizon=horizon,
        structured_guidance=None,
        include_capital=True,
    )
    # Equibles per-share economics augmentation (factual only; never alters
    # forecasts, expected returns or valuation). Assigned back onto
    # operating_intelligence so the final result carries the same value.
    try:
        from .equibles_research import augment_capital_allocation_with_equibles  # pylint: disable=import-outside-toplevel

        operating_intelligence["capital_allocation"] = augment_capital_allocation_with_equibles(
            operating_intelligence.get("capital_allocation"),
            equibles_document.get("equibles") or {},
            financial_package,
        )
        interventions.append("equibles_capital_allocation_augmented")
    except Exception as exc:  # pylint: disable=broad-except
        interventions.append(f"equibles_capital_augmentation_unavailable:{type(exc).__name__}")
    independent_operating_forecast = operating_intelligence.get("independent_forecast") or {}
    operating_history = operating_intelligence.get("operating_history") or {}
    cached_driver_evidence = acquire_cached_operating_evidence(
        _operating_document,
        cache_dir=cache_root,
        as_of=as_of.date().isoformat(),
        ticker=company_id,
    )
    driver_evidence = list(evidence) + list(cached_driver_evidence.get("evidence") or [])
    operating_drivers = extract_operating_drivers(
        classification=classification.to_dict(),
        segment_financials=profile.get("segment_financials") or {},
        evidence=driver_evidence,
        as_of=as_of,
        subject_id=company_id,
    )
    driver_extraction = loop_state.get("operating_driver_extraction") or {}
    operating_kpi_comparison = None
    if driver_extraction.get("facts"):
        operating_kpi_comparison = merge_extracted_driver_facts(
            operating_drivers,
            driver_extraction["facts"],
            classification=classification.to_dict(),
            segment_financials=profile.get("segment_financials") or {},
            evidence_by_id={str(row["evidence_id"]): row for row in driver_evidence if row.get("evidence_id")},
            as_of=as_of,
            subject_id=company_id,
        )
    profile["operating_drivers"] = {
        "available": operating_drivers.get("available"),
        "driver_count": operating_drivers.get("driver_count"),
        "discovered_kinds": operating_drivers.get("discovered_kinds"),
        "drivers": operating_drivers.get("drivers"),
        "pairs": operating_drivers.get("pairs"),
        "counts": operating_drivers.get("counts"),
        "coverage": operating_drivers.get("coverage"),
        "refusals": operating_drivers.get("refusals"),
        "limitations": operating_drivers.get("limitations"),
    }
    progress.step("10/19 cost of capital")
    # 8. Cost of capital with peer beta inputs and domicile country exposure.
    domicile = _issuer_domicile_from_evidence(evidence)
    if domicile:
        market["domicile_country"] = domicile["country"]
        market["domicile_country_evidence"] = domicile
        interventions.append(f"issuer_domicile:{domicile['country']}")
    exposures, exposure_basis, exposure_warning = _country_exposure(
        market,
        cap_data,
        domicile_country=market.get("domicile_country"),
        reporting_currency=financial_package.get("reporting_currency"),
    )
    if exposure_warning:
        interventions.append(f"country_exposure_fallback:{exposure_warning}")
    beta_own = market.get("beta")
    beta_data = {
        "company_beta": robust_beta.get("company_beta_detail")
        or (
            {"beta": beta_own, "source": (market.get("beta_detail") or {}).get("source") or "market profile beta", "window": (market.get("beta_detail") or {}).get("window") or "provider estimate"}
            if beta_own is not None
            else None
        ),
        "peers": _peer_beta_data(peers)["peers"],
        "beta_reliability": {
            "status": robust_beta.get("reliability"),
            "raw_company_beta": robust_beta.get("raw_company_beta"),
            "selected_company_beta": robust_beta.get("selected_own_beta"),
            "uncertainty_range": robust_beta.get("uncertainty_range"),
            "selection_basis": robust_beta.get("selection_basis"),
            "candidates": robust_beta.get("candidates"),
            "peer_betas": robust_beta.get("peer_betas"),
            "warnings": robust_beta.get("warnings"),
        },
        "beta_uncertainty_range": robust_beta.get("uncertainty_range"),
        "beta_candidates": robust_beta.get("candidates"),
        "selection_basis": robust_beta.get("selection_basis"),
    }
    if beta_own is None:
        beta_data["company_beta"] = {"beta": 1.0, "source": "fallback beta 1.0 (company monthly beta unavailable)", "window": "fallback"}
        interventions.append("beta_fallback: company monthly beta unavailable; used 1.0 with disclosed low confidence")
    cost_cap = None
    if price_available and not claims_refusal:
        cost_cap = build_cost_of_capital(
            profile,
            cap_data,
            company_id=company_id,
            exposures=exposures,
            exposure_basis=exposure_basis + "; peer beta set from discovered peer profiles",
            beta_data=beta_data,
            reference=reference,
            as_of=as_of,
        )
    elif not price_available:
        interventions.append("cost_of_capital_refused: WACC/DCF requires a market capitalisation that depends on a listing price")
    else:
        interventions.append("cost_of_capital_refused: unresolved claims prevent a verified debt/equity-weighted WACC")
    progress.step("11/19 forecasts, guidance and AI assumptions")
    # 9. Fallback forecast assumptions and AI forecast proposal.
    fallback_fixture = _fallback_assumptions(history_rows, financial_package["company_inputs"]["actuals"], horizon)
    fallback_fixture["archetype"] = archetype
    # R3: structured management guidance + promise-ledger integration. Built from acquired evidence and
    # financial history; provides bounded assumption hints (only when the ledger credit is sufficient) and
    # a later agree/differ/incomparable comparison against the internal model (never forcing the model).
    structured_guidance = build_structured_guidance(
        {"evidence": evidence, "financial_package": financial_package},
        as_of=as_of.isoformat() if hasattr(as_of, "isoformat") else str(as_of),
        currency=profile.get("reporting_currency"),
        subject_id=company_id,
    )
    share_targets = []
    for commitment in structured_guidance.get("commitments") or []:
        if commitment.get("metric") not in {"diluted_share_count", "shares_outstanding"}:
            continue
        if commitment.get("superseded_by_actual"):
            continue
        share_targets.append(
            {
                "period": commitment.get("period"),
                "low": commitment.get("low"),
                "high": commitment.get("high"),
                "midpoint": commitment.get("midpoint"),
                "unit": commitment.get("unit"),
                "published": commitment.get("published"),
                "evidence_ids": commitment.get("source_evidence_ids") or [],
                "status": commitment.get("status"),
                "applied_to_valuation_denominator": False,
                "reason": (
                    "evidence-backed forward share-count target recorded but not applied to the current per-share denominator: "
                    "future reductions require buyback cash outflow; applying them without deducting that outflow would double-count "
                    "the buyback benefit, and applying a current point-in-time count inconsistently with weighted-average periods is forbidden"
                ),
            }
        )
    share_bridge = dict(profile.get("share_count_bridge") or {})
    share_bridge["subsequent_evidence_backed_targets"] = share_targets
    share_bridge["subsequent_targets_applied_to_valuation"] = False
    share_bridge["buyback_double_count_policy"] = (
        "Negative net share changes (buybacks) are not applied to the valuation denominator unless buyback cash outflow is explicitly "
        "modeled/deducted; positive dilution is applied only when SBC is added back to FCFF."
    )
    profile["share_count_bridge"] = share_bridge
    guidance_hints = guidance_assumption_hints(structured_guidance)
    structured_guidance["hint_block"] = {
        "available": guidance_hints.get("available"),
        "credibility": guidance_hints.get("credibility"),
        "hints": guidance_hints.get("hints"),
        "note": guidance_hints.get("note"),
    }
    management_quality = management_quality_from_ledger(structured_guidance)
    guidance_reconciliation = reconcile_independent_with_guidance(independent_operating_forecast, structured_guidance)
    # Fallback anchors based on profile actuals in valuation currency and history ratios are currency invariant.
    prompt_profile = {
        "company_id": company_id,
        "name": profile["name"],
        "ticker": ticker,
        "archetype": archetype,
        "reporting_currency": profile["reporting_currency"],
        "valuation_currency": profile["valuation_currency"],
        "shares_m": profile["shares"],
        "actuals": profile["actuals"],
        "history": history_rows,
        "operating_drivers": profile.get("operating_drivers") or {},
        "claims": {
            k: v
            for k, v in profile["claims"].items()
            if k
            not in {
                "excess_cash",
                "total_debt",
                "leases",
                "minority_interest",
                "preferred_stock",
                "other_claims",
                "nonoperating_assets",
                "finance_lease_liabilities",
                "operating_lease_liabilities",
                "short_term_investments",
                "cash_and_equivalents",
            }
        },
    }
    proposal = propose_forecast_assumptions(
        ai_client,
        company_id=company_id,
        profile=prompt_profile,
        evidence=evidence,
        dependencies_summary=_dependency_summary(dependencies),
        horizon=horizon,
        compact=True,
        guidance_hints=(structured_guidance or {}).get("hint_block") if isinstance(structured_guidance, dict) else None,
    )
    base_assumptions, ai_validation = build_base_assumptions(
        fallback_fixture,
        proposal if proposal.get("payload") else None,
        horizon=horizon,
        evidence_by_id=evidence_by_id,
        profile=profile,
    )
    ai_validation["proposal_call"] = proposal.get("call")
    ai_validation["proposal_mode"] = proposal.get("mode")
    # R9 business-specific operating drivers: apply a validated volume x price revenue path ONCE (only when
    # both factors are sourced and reconciled to reported revenue); otherwise the model is unchanged and the
    # refusal/driver limitation is recorded. This is the single revenue_growth layer; scenario overlays and
    # dependency schedules remain separate and reconciled downstream.
    # The driver path requires validated forward volume AND price paths; absent those (the common case) the
    # function refuses and the model is unchanged + the refusal is recorded. We supply any acquired forward
    # guidance so that, when validated forward driver paths exist, they are used; we never fabricate them.
    prior_growth_row = next((row for row in base_assumptions if isinstance(row, dict) and row.get("metric") == "revenue_growth" and isinstance(row.get("values"), list)), None)
    prior_growth_path = [float(value) for value in (prior_growth_row or {}).get("values") or [] if isinstance(value, (int, float))]
    profile_actual_revenue = (profile.get("actuals") or {}).get("revenue")
    reporting_to_valuation_rate = float(profile.get("reporting_to_valuation_rate") or financial_package.get("fx_translation", {}).get("reporting_per_valuation") or 1.0)
    reporting_actual_revenue = (
        float(profile_actual_revenue) * reporting_to_valuation_rate if isinstance(profile_actual_revenue, (int, float)) and profile_actual_revenue > 0 and reporting_to_valuation_rate > 0 else None
    )
    guidance_driver_proposal = propose_driver_forecast(
        drivers=operating_drivers,
        history=history_rows,
        horizon=horizon,
        forward_guidance=structured_guidance if isinstance(structured_guidance, dict) else None,
        base_revenue_override=reporting_actual_revenue,
        subsequent_growth=prior_growth_path or None,
    )
    final_driver_forecast, final_adoption = select_final_forecast_driver(
        independent_operating_forecast,
        guidance_reconciliation,
        guidance_driver_proposal,
    )
    if final_driver_forecast and final_driver_forecast.get("available"):
        base_assumptions, driver_apply_meta = apply_driver_forecast(assumptions=base_assumptions, driver_forecast=final_driver_forecast)
    else:
        driver_apply_meta = {
            "applied": False,
            "margin_applied": False,
            "reasons": ["no independent operating forecast or applicable guidance path was available"],
        }
    driver_forecast = final_driver_forecast or guidance_driver_proposal
    ai_validation["operating_driver_forecast"] = {
        **driver_apply_meta,
        "extraction": {key: operating_drivers.get(key) for key in ("available", "coverage", "refusals", "limitations")},
        "refusals": (driver_forecast or {}).get("refusals") or [],
        "final_adoption_policy": final_adoption,
        "guidance_proposal_available": bool(guidance_driver_proposal.get("available")),
        "guidance_proposal_basis_kind": guidance_driver_proposal.get("basis_kind"),
    }
    ai_validation["independent_operating_forecast"] = {
        key: independent_operating_forecast.get(key)
        for key in (
            "available",
            "guidance_blind",
            "frozen_before_guidance",
            "base_year",
            "base_revenue",
            "base_source",
            "forecast_years",
            "basis_kind",
            "forecast_classification",
            "is_independent_operating_forecast",
            "mechanism",
            "revenue_growth",
            "operating_margin",
            "margin_basis_kind",
            "explained_share_history",
            "unexplained_residual_share",
            "factor_freshness",
            "latest_joint_comparable_period",
            "effective_forecast_evidence_freshness",
            "latest_observation_lag_days",
            "confidence",
            "historical_sample_quality",
            "scope_reliability",
            "forecast_method_reliability",
            "reliability",
            "unresolved_differences",
            "uncertainty",
            "limitations",
            "refusal",
            "input_fingerprint",
        )
    }
    ai_validation["guidance_reconciliation"] = guidance_reconciliation
    # Peer intelligence shares the same frozen evidence and analytical services; it is exposed as a
    # separate challenge/relative-valuation view and never silently overwrites the standalone forecast.
    peer_economic_intelligence = None
    try:
        from .peer_intelligence import run_peer_intelligence  # pylint: disable=import-outside-toplevel

        peer_document_view = {
            "ticker": ticker,
            "identity": identity,
            "as_of": iso_utc(as_of),
            "financial_package": financial_package,
            "profile": profile,
            "market": market,
            "evidence": evidence,
            "peers": peers,
            "independent_operating_forecast": independent_operating_forecast,
            "guidance_reconciliation": guidance_reconciliation,
            "cost_of_capital": cost_cap,
        }
        peer_offline = offline_mode_requested()
        depth_config = {
            "quick": {"financial_level": 2, "max_candidates": 6, "business_acquisition_limit": 2, "financial_acquisition_limit": 6},
            "standard": {"financial_level": 3, "max_candidates": 10, "business_acquisition_limit": 4, "financial_acquisition_limit": 4},
            "deep": {"financial_level": 4, "max_candidates": 15, "business_acquisition_limit": 8, "financial_acquisition_limit": 6},
        }[depth]
        peer_config = {
            **depth_config,
            "offline": peer_offline,
            "acquire_missing": not peer_offline,
        }
        peer_cache = Path(os.environ.get("INVEST_PEER_CACHE_DIR", ".cache/invest/peer_financials"))
        peer_acquire_fn = None
        if not peer_offline:
            from .financial_acquisition import acquire_financials  # pylint: disable=import-outside-toplevel

            peer_acquire_fn = acquire_financials
        peer_ai_client = ai_client if (depth == "deep" and not peer_offline) else None
        peer_economic_intelligence = run_peer_intelligence(
            peer_document_view,
            config=peer_config,
            ai_client=peer_ai_client,
            cache_dir=peer_cache,
            acquire_fn=peer_acquire_fn,
        )
        ai_validation["peer_forecast_challenge"] = peer_economic_intelligence.get("forecast_challenge")
    except Exception as exc:  # pylint: disable=broad-except
        peer_economic_intelligence = {"available": False, "error": f"{type(exc).__name__}: {exc}", "limitations": ["peer intelligence integration failed without altering the standalone analysis"]}
    competitive_intelligence = {
        "available": False,
        "limitations": ["competitive intelligence analysis unavailable without altering the standalone analysis"],
    }
    try:
        from .competitive_intelligence import build_competitive_intelligence  # pylint: disable=import-outside-toplevel

        competitive_intelligence = build_competitive_intelligence(
            evidence,
            ticker=company_id,
            name=profile.get("name"),
            peers=peers,
            peer_economic_intelligence=peer_economic_intelligence,
            operating_drivers=operating_drivers,
            research=research,
            operating_history=operating_history,
            as_of=iso_utc(as_of),
        )
    except Exception as exc:  # pylint: disable=broad-except
        interventions.append(f"competitive_intelligence_unavailable:{type(exc).__name__}")
    # Terminal assumptions proposed by AI (optional; fallback used if absent/rejected).
    saved_terminal = {}
    for row in ai_validation.get("accepted", []):
        if row.get("metric") in {"terminal_growth", "terminal_roi", "terminal_margin"} and row.get("values"):
            value = float(row["values"][-1])
            if row["metric"] == "terminal_growth" and not -0.05 <= value <= 0.08:
                continue
            if row["metric"] in {"terminal_roi", "terminal_margin"} and not 0 < value <= 1:
                continue
            saved_terminal[row["metric"]] = {"value": value, "provenance": row.get("provenance"), "rationale": row.get("rationale"), "mechanism": row.get("mechanism")}
    assumptions_fixture = _terminal_fixture(fallback_fixture, saved_terminal)
    progress.step("12/19 economic validation and adversarial review")
    # 10. Economic validation + adversarial review before acceptance.
    economic_validation = validate_economic_forecast(
        profile=profile,
        assumptions=base_assumptions,
        ai_validation=ai_validation,
        history=history_rows,
        peers=peers,
        evidence=evidence,
        conditions=acquisition["conditions_report"],
        dependencies=dependencies,
        horizon=horizon,
    )
    final_base_assumptions = economic_validation.get("accepted_assumptions", base_assumptions)
    # Build and validate assumptions from unadjusted actuals. Apply the bridge only
    # after economic revisions, then test exactly the accepted valuation assumptions.
    # The final consumed path is revalidated after the bridge (and after any revision it
    # triggers), so valuation never consumes assumptions validated only on pre-bridge actuals.
    if accounting_bridge.get("applies_to_forecast"):
        profile["actuals"] = apply_accounting_bridge_to_actuals(profile["actuals"], accounting_bridge)
    accounting_bridge, accounting_bridge_verification, final_base_assumptions, economic_validation = _revalidate_final_forecast_after_bridge(
        profile,
        final_base_assumptions,
        economic_validation,
        history=history_rows,
        peers=peers,
        evidence=evidence,
        conditions=acquisition["conditions_report"],
        dependencies=dependencies,
        horizon=horizon,
        accounting_bridge=accounting_bridge,
        unadjusted_actuals=_pre_bridge_actuals,
        evidence_by_id=evidence_by_id,
        ai_validation=ai_validation,
        interventions=interventions,
    )
    if economic_validation.get("post_bridge_revalidations"):
        interventions.append("post_bridge_forecast_revalidation:" + ",".join(str(row.get("bridge_status")) for row in economic_validation["post_bridge_revalidations"]))
    if accounting_bridge.get("applies_to_forecast"):
        interventions.append(f"accounting_bridge:{accounting_bridge['archetype']}")
    ai_validation["accounting_bridge_verification"] = accounting_bridge_verification
    adversarial = run_adversarial_review(
        ai_client=ai_client,
        profile=profile,
        assumptions=final_base_assumptions,
        evidence=evidence,
        economic_validation=economic_validation,
        peers=peers,
        dependencies=dependencies,
        conditions=acquisition["conditions_report"],
    )
    if depth in {"standard", "deep"} and not offline_mode_requested():
        _check_adversarial_disclosure(
            adversarial,
            ai_client=ai_client,
            assumptions=final_base_assumptions,
            evidence=evidence,
            evidence_by_id=evidence_by_id,
            profile=profile,
            identity={**identity, "ticker": ticker},
            economic_validation=economic_validation,
            http=http,
            as_of=as_of,
        )
    ai_validation["economic_validation"] = economic_validation
    ai_validation["adversarial_review"] = adversarial
    business_driver_assessment = {"available": False, "rows": [], "limitations": ["business-driver assessment unavailable"]}
    try:
        from .operating_drivers import build_business_driver_assessment  # pylint: disable=import-outside-toplevel

        business_driver_assessment = build_business_driver_assessment(
            operating_drivers,
            operating_history=operating_history,
            guidance=structured_guidance,
            competitive_intelligence=competitive_intelligence,
        )
    except Exception as exc:  # pylint: disable=broad-except
        interventions.append(f"business_driver_assessment_unavailable:{type(exc).__name__}")
    company_scenario_bundle = {"available": False, "scenarios": {}, "limitations": ["company-specific scenarios unavailable"]}
    try:
        from .company_scenarios import build_company_scenarios  # pylint: disable=import-outside-toplevel

        company_scenario_bundle = build_company_scenarios(
            base_assumptions=final_base_assumptions,
            assumptions_fixture=assumptions_fixture,
            profile=profile,
            history=history_rows,
            guidance=structured_guidance,
            economic_validation=economic_validation,
            operating_drivers=operating_drivers,
            business_driver_assessment=business_driver_assessment,
            competitive_intelligence=competitive_intelligence,
            operating_history=operating_history,
        )
    except Exception as exc:  # pylint: disable=broad-except
        interventions.append(f"company_specific_scenarios_unavailable:{type(exc).__name__}")
    valuation_scenarios = {**GENERIC_SCENARIOS, **company_scenario_bundle.get("scenarios", {})}
    progress.step("13/19 independent valuation and scenarios")
    # 11. Independent valuation with dependency schedules, peer method, scenarios, reverse DCF, sensitivities.
    # Valuation is explicitly refused when a listing price is unavailable (it cannot be fabricated).
    valuation_reliability_refusal = None
    if price_available and claims_refusal:
        # The claim bridge is unresolved (missing debt/cash is never treated as zero). Research and
        # financial analysis have already succeeded; publish an explicit valuation refusal instead.
        valuation_reliability_refusal = claims_refusal
        valuation = _refused_valuation(valuation_reliability_refusal)
        valuation["profile"] = profile
        valuation["cost_of_capital"] = None
        _ensure_valuation_refusal(valuation)
        valuation_reliability = _refused_valuation_reliability(valuation_reliability_refusal)
        valuation["valuation_reliability"] = valuation_reliability
        isolated_factor_valuations = {}
        interventions.append("valuation_refused:" + valuation_reliability_refusal)
    elif price_available:
        provider = _scenario_schedule_provider(profile, dependencies)
        valuation = _value_company_with_refusal(
            profile,
            cost_cap,
            base_assumptions=final_base_assumptions,
            assumptions_fixture=assumptions_fixture,
            valuation_assumptions_all={"scenarios": valuation_scenarios},
            evidence_by_id=evidence_by_id,
            peer_metrics=_peer_metrics_for_engine(peers),
            ai_validation=ai_validation,
            horizon=horizon,
            dependency_schedule_provider=provider,
        )
        valuation["cost_of_capital"] = cost_cap
        valuation["profile"] = profile
        _ensure_valuation_refusal(valuation)
        if valuation.get("refused"):
            interventions.append("valuation_refused:" + str(valuation.get("refusal_reason")))
        valuation_reliability = assess_cost_of_capital_valuation_reliability(cost_cap, valuation)
        valuation["valuation_reliability"] = valuation_reliability
        if valuation_reliability.get("central_estimate_refused"):
            interventions.append("cost_of_capital_valuation_reliability:" + ",".join(valuation_reliability.get("refusal_reasons") or []))
        if valuation.get("refused"):
            isolated_factor_valuations = {}
        else:
            isolated_factor_valuations = _run_isolated_factor_valuations(
                profile=profile,
                cost_cap=cost_cap,
                base_assumptions=final_base_assumptions,
                assumptions_fixture=assumptions_fixture,
                evidence_by_id=evidence_by_id,
                peer_metrics=_peer_metrics_for_engine(peers),
                ai_validation=ai_validation,
                horizon=horizon,
                dependencies=dependencies,
                base_valuation=valuation,
            )
            _enrich_dependency_lifecycle(dependencies, valuation, isolated_factor_valuations)
    else:
        valuation_reliability_refusal = f"valuation_refused_missing_market_price: {price_refusal_reason}"
        valuation = {
            "applicable": False,
            "refused": True,
            "refusal_reasons": [valuation_reliability_refusal],
            "methods": [],
            "scenarios": {},
            "base_value_per_share": None,
            "base_upside_downside_pct": None,
            "profile": profile,
            "cost_of_capital": None,
        }
        _ensure_valuation_refusal(valuation)
        valuation_reliability = _refused_valuation_reliability(valuation_reliability_refusal)
        valuation["valuation_reliability"] = valuation_reliability
        isolated_factor_valuations = {}
        interventions.append(valuation_reliability_refusal)
    market_counterthesis = {"available": False, "conclusion": "not_assessed"}
    if price_available and not valuation.get("refused"):
        try:
            from .company_scenarios import assess_market_counterthesis  # pylint: disable=import-outside-toplevel

            market_counterthesis = assess_market_counterthesis(valuation, company_scenario_bundle, cost_cap)
        except Exception as exc:  # pylint: disable=broad-except
            interventions.append(f"market_counterthesis_unavailable:{type(exc).__name__}")
    progress.step("14/19 reliability, claim bounds and valuation freeze")
    # 12. Claim bounds, uncertainty and conditional/refusal handling.
    claims_bounds = _compute_claim_bounds(profile, peers, financial_package["company_inputs"].get("stale_metrics", {}), valuation)
    economic_failures = [str(item) for item in (economic_validation.get("material_validation_failures") or [])]
    point_estimate_refusal_reasons = list(claims_bounds.get("refusal_reasons", [])) + list(valuation_reliability.get("refusal_reasons", []))
    if valuation.get("domain_signoff_outstanding"):
        point_estimate_refusal_reasons.append("domain_signoff_outstanding")
    for failure in economic_failures:
        reason = f"economic_validation_failure:{failure}"
        if reason not in point_estimate_refusal_reasons:
            point_estimate_refusal_reasons.append(reason)
    if valuation.get("refused") and valuation.get("refusal_reason") and valuation["refusal_reason"] not in point_estimate_refusal_reasons:
        point_estimate_refusal_reasons.append(valuation["refusal_reason"])
    point_estimate_justified = (
        valuation.get("base_value_per_share") is not None
        and not valuation.get("refused")
        and not valuation.get("domain_signoff_outstanding")
        and not claims_bounds.get("point_estimate_refused")
        and not valuation_reliability.get("central_estimate_refused")
        and not economic_failures
    )
    if adv_high := [c for c in adversarial.get("material_challenges", []) if str(c.get("severity", "")).lower() == "high"]:
        interventions.append(f"adversarial_high_severity_challenges:{len(adv_high)}")
    # 13. Freeze internal valuation BEFORE external analyst data retrieval.
    if price_available:
        frozen_payload = build_frozen_valuation_payload(
            profile, valuation, as_of, include_refused_methods=False,
            withhold_reasons=None if point_estimate_justified else (point_estimate_refusal_reasons or ["no_publishable_point"]),
        )
        frozen = freeze_valuation(frozen_payload, as_of=as_of)
    else:
        frozen = {"fingerprint": None, "refused": True, "refusal_reasons": [valuation_reliability_refusal]}
    frozen_at = iso_utc(datetime.now(UTC))
    progress.step("15/19 external analyst cross-checks")
    # 14. External analyst cross-checks acquired only after freeze.
    external_raw = fetch_external_analyst_checks(
        http,
        ticker=ticker,
        fmp_key=env("FMP_API_KEY"),
        finnhub_key=env("FINNHUB_API_KEY"),
        skip_fmp=not bool(market.get("fmp_available", True)),
        as_of=as_of,
    )
    external_for_compare = external_raw
    _frozen_has_value = bool(frozen.get("value_per_share") is not None or (frozen.get("payload") or {}).get("base_value_per_share") is not None)
    try:
        external_comparison = (
            compare_frozen_to_external(frozen_valuation=frozen, external=external_for_compare)
            if price_available and not frozen.get("refused") and _frozen_has_value
            else {
                "difference": {"external_target_consensus": (external_raw.get("analyst_targets") or {}).get("targetConsensus")},
                "note": "internal valuation refused or conditional without a published base; comparison withheld",
            }
        )
    except (ValidationError, ValueError, KeyError, ProviderError) as exc:
        external_comparison = {"error": f"{type(exc).__name__}: {exc}", "difference": {"external_target_consensus": None}}
    if isinstance(external_comparison, dict):
        external_comparison["forward_consensus_comparison"] = compare_forward_consensus(
            independent_operating_forecast,
            external_raw.get("equibles_estimates"),
            as_of=as_of,
            valuation_currency=market.get("price_currency"),
        )
        if external_raw.get("equibles_estimates"):
            external_comparison["equibles_estimates"] = {
                key: value
                for key, value in external_raw["equibles_estimates"].items()
                if key in {"provider", "available", "stale", "limitations", "scope", "provenance", "annual_revenue", "annual_eps"}
            }
        # Post-freeze multiples context only: present in the external
        # raw/comparison surface, never in forecast or frozen valuation.
        if external_raw.get("equibles_valuation_multiples"):
            external_comparison["equibles_valuation_multiples"] = external_raw["equibles_valuation_multiples"]
    progress.step("16/19 forecast stability runs")
    # 15. Optional repeated AI forecast stability for this company (separate budget).
    stability = None
    if stability_runs and stability_runs > 1 and not claims_refusal:
        fallback_base, fallback_validation = build_base_assumptions(fallback_fixture, None, horizon=horizon, evidence_by_id=evidence_by_id, profile=profile)
        stability_context = {
            "profile": profile,
            "cost_cap": cost_cap,
            "fallback": {**fallback_fixture, "base_assumptions": fallback_base, "ai_validation": fallback_validation},
            "evidence": evidence,
            "valuation_assumptions_all": {"scenarios": valuation_scenarios},
            "peer_metrics": _peer_metrics_for_engine(peers),
            "prompt_profile": prompt_profile,
            "history": history_rows,
            "peers": peers,
            "conditions": acquisition["conditions_report"],
            "dependencies": dependencies,
            "primary_value": valuation.get("base_value_per_share"),
            "primary_metrics": _metrics_from_run(final_base_assumptions, assumptions_fixture),
            "as_of": iso_utc(as_of),
        }
        stability = run_forecast_stability(
            companies={company_id: stability_context}, runs_per_company=int(stability_runs), budget_eur=float(stability_budget_eur), horizon=horizon, cache_root=cache_root / "_stability"
        )
        stability = stability["companies"].get(company_id)
    progress.step("17/19 confidence, attractiveness and red-flag integration")
    # 16. Confidence, uncertainty and attractiveness separation.
    confidence = None
    eligibility = None
    # Scenario-specific forecasts and valuation range.
    scenarios = {}
    for sid, row in (valuation.get("scenarios") or {}).items():
        if not isinstance(row, dict):
            continue
        scenario_value = row.get("value_per_share")
        base_scenario_value = valuation.get("base_value_per_share") if sid != "base" else scenario_value
        if sid == "base" or scenario_value is None or base_scenario_value is None:
            company_outcome = "base" if sid == "base" else "not_applicable"
        elif float(scenario_value) > float(base_scenario_value) + 1e-12:
            company_outcome = "favorable_company_outcome"
        elif float(scenario_value) < float(base_scenario_value) - 1e-12:
            company_outcome = "adverse_company_outcome"
        else:
            company_outcome = "neutral_company_outcome"
        scenario_label = row.get("scenario_label") or sid
        scenarios[sid] = {
            "value_per_share": scenario_value,
            "value_change_vs_base_per_share": (float(scenario_value) - float(base_scenario_value)) if scenario_value is not None and base_scenario_value is not None else None,
            "upside_downside_pct": ((row.get("value_per_share") / profile["price"] - 1.0) * 100.0) if row.get("value_per_share") is not None and profile["price"] else None,
            "scenario_type": row.get("scenario_type"),
            "scenario_label": scenario_label,
            "shared_scenario_id": row.get("shared_scenario_id") or sid,
            "factor_direction": row.get("factor_direction"),
            "scenario_semantics": row.get("scenario_semantics"),
            "is_company_specific": bool(row.get("is_company_specific")),
            "company_outcome_class": company_outcome,
            "company_outcome_label": ("Base case" if sid == "base" else f"{scenario_label}; company-level economic outcome: {company_outcome.replace('_', ' ')}"),
            "is_comprehensive_company_level_bear_bull": bool(sid == "base" or (row.get("is_company_specific") and row.get("comprehensive_adverse_base_favorable_case"))),
            "comprehensive_adverse_base_favorable_case": row.get("comprehensive_adverse_base_favorable_case"),
            "channels_modeled": row.get("channels_modeled"),
            "channels_omitted": row.get("channels_omitted"),
            "scenario_evidence": row.get("scenario_evidence"),
            "assumption_changes": row.get("assumption_changes"),
            "terminal_assumptions": row.get("terminal_assumptions"),
            "interpretation_note": row.get("interpretation_note"),
            "financial_estimates": row.get("financial_estimates"),
        }
    scenario_values = [row["value_per_share"] for row in scenarios.values() if row.get("value_per_share") is not None]
    method_values = [
        ((m.get("outputs") or {}).get("value_per_share")) for m in valuation.get("methods", []) if m.get("applicable", True) and (m.get("outputs") or {}).get("value_per_share") is not None
    ]
    range_low = min([*scenario_values, *method_values, claims_bounds.get("low_value_per_share", 0.0)]) if (scenario_values or method_values) else None
    range_high = max([*scenario_values, *method_values, claims_bounds.get("high_value_per_share", 0.0)]) if (scenario_values or method_values) else None
    sensitivity_values = _sensitivity_grid_values(valuation.get("sensitivity"))
    sensitivity_range = {
        "low": min(sensitivity_values) if sensitivity_values else None,
        "high": max(sensitivity_values) if sensitivity_values else None,
        "count": len(sensitivity_values),
        "basis": "min/max of discount-rate/terminal-growth and growth/margin sensitivity grid outcomes; deterministic one-at-a-time perturbations, not a confidence interval",
    }
    combined_values = [v for v in [*scenario_values, *method_values, *sensitivity_values] if v is not None]
    plausible_low = min(combined_values) if combined_values else None
    plausible_high = max(combined_values) if combined_values else None
    includes_sensitivity = bool(
        sensitivity_values and plausible_low is not None and ((range_low is not None and plausible_low < range_low - 1e-9) or (range_high is not None and plausible_high > range_high + 1e-9))
    )
    valuation_range = {
        "low": range_low,
        "base": valuation.get("base_value_per_share"),
        "high": range_high,
        "basis": "min/max of scenario values, applicable method outputs and claim-bound equity range; not a probability-weighted confidence interval",
        "claim_bound_low": claims_bounds.get("low_value_per_share"),
        "claim_bound_high": claims_bounds.get("high_value_per_share"),
        "method_values": method_values,
        "scenario_values": scenario_values,
        "sensitivity_range": sensitivity_range,
        "plausible_range": {
            "low": plausible_low,
            "high": plausible_high,
            "basis": "combined min/max across scenarios, methods, claim bounds and named sensitivity outcomes",
            "includes_sensitivity_outcomes": includes_sensitivity,
            "reconciliation": (
                f"WACC/terminal/growth sensitivities span {sensitivity_range['low']:.2f}-{sensitivity_range['high']:.2f}, extending the scenario/method range; the published low/high excludes discount-rate sensitivity by design and is reconciled here."
                if includes_sensitivity
                else "sensitivity outcomes fall within the scenario/method range"
            ),
        },
    }
    # Dependency integrated valuation changes per shared scenario.
    dependency_value_impacts = {}
    base_value = valuation.get("base_value_per_share")
    for sid in ("GLOBAL_INFLATION_SHOCK", "SUPPLY_DISRUPTION", "TARIFF_ESCALATION_PARTIAL_YEAR", "GLOBAL_STRONGER_GROWTH", "GLOBAL_CONTRACTION"):
        if sid in scenarios and scenarios[sid].get("value_per_share") is not None and base_value:
            scenario_audit = (valuation.get("scenario_audit") or {}).get(sid) or {}
            schedule_source = (scenario_audit.get("dependency_schedule") or {}).get("source")
            generic_overlay = bool(scenario_audit.get("generic_overlay_applied"))
            dependency_value_impacts[sid] = {
                "value_delta_per_share": scenarios[sid]["value_per_share"] - base_value,
                "value_change_pct": (scenarios[sid]["value_per_share"] / base_value - 1.0) * 100.0,
                "channels_modeled": scenarios[sid].get("channels_modeled"),
                "dependency_schedule_source": schedule_source,
                "generic_overlay_applied": generic_overlay,
                "dependency_only": bool(schedule_source == "generic_m51_dependency_schedule" and not generic_overlay),
            }
    progress.step("18/19 production event intelligence")
    # 16b. Production event intelligence: progressive cached standards/deep acquisition, substantive
    # evidence, relevance/materiality, duration, dependencies and engine valuation where scenarios
    # are supplied. Runs after valuation so it consumes the same frozen company context.
    try:
        from ..data.http import OfflineViolation  # pylint: disable=import-outside-toplevel
        from .event_pipeline import summarize_company_event_intelligence  # pylint: disable=import-outside-toplevel

        offline_events = str(os.environ.get("INVEST_OFFLINE", "")).strip().lower() in {"1", "true", "yes", "on"}
        event_intelligence = summarize_company_event_intelligence(
            {
                "ticker": ticker,
                "as_of": as_of.isoformat(),
                "research_depth": depth,
                "identity": {**identity, "company_id": company_id, "ticker": ticker},
                "profile": profile,
                "research": research,
                "evidence": evidence,
                "dependencies": dependencies,
                "disclosed_sensitivities": disclosed_sensitivities,
                "forecast": {
                    "assumptions": final_base_assumptions,
                    "assumptions_fixture": assumptions_fixture,
                    "base_forecast": valuation.get("base_forecast"),
                },
                "valuation": valuation,
                "thesis": research.get("thesis") if isinstance(research.get("thesis"), dict) else None,
                "event_scenarios": event_scenarios if isinstance(event_scenarios, list) else None,
            },
            depth=depth,
            http=http,
            online=not offline_events,
            event_cache_dir=event_cache_dir,
            ai_client=ai_client,
        )
    except OfflineViolation:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        event_intelligence = {
            "schema": "m7_5_4b_1_company_event_intelligence_summary_v2",
            "available": False,
            "error": f"{type(exc).__name__}: {str(exc)[:200]}",
            "limitations": ["event intelligence summary unavailable; existing analysis results are unaffected"],
            "ai_calls": 0,
            "ai_eur": 0.0,
        }
    research["event_intelligence_summary"] = event_intelligence
    progress.step("19/19 assemble research report")
    # 17. Assemble research report result.
    ai_after = ai_client.usage_summary()
    ai_usage = {
        "calls": int(ai_after.get("calls", 0)) - int(ai_before.get("calls", 0)),
        "input_tokens": int(ai_after.get("input_tokens", 0)) - int(ai_before.get("input_tokens", 0)),
        "output_tokens": int(ai_after.get("output_tokens", 0)) - int(ai_before.get("output_tokens", 0)),
        "estimated_cost_usd": float(ai_after.get("estimated_cost_usd", 0.0)) - float(ai_before.get("estimated_cost_usd", 0.0)),
        "estimated_cost_eur": float(ai_after.get("estimated_cost_eur", 0.0)) - float(ai_before.get("estimated_cost_eur", 0.0)),
    }
    http_metrics = http.metrics()
    source_urls = sorted(
        {
            str(url)
            for url in [
                *((financial_package["company_inputs"].get("source_urls") or {}).values()),
                market.get("source_url"),
                *external_raw.get("sources", []),
                *[record.get("source_url") for record in evidence],
            ]
            if url
        }
    )
    # R3: compare structured guidance against the internal model after valuation so absolute capex/revenue
    # levels are available; disagreements are surfaced (agree/differ/incomparable) and never force the model.
    annual_report_date = str(((financial_package.get("company_inputs") or {}).get("annual_filing") or {}).get("report_date") or "")
    try:
        fiscal_year_end_month = int(annual_report_date[5:7])
    except (TypeError, ValueError):
        fiscal_year_end_month = None
    forecast_start_year = (int(driver_forecast["base_year"]) + 1) if isinstance((driver_forecast or {}).get("base_year"), (int, float)) else None
    guidance_extraction = loop_state.get("guidance_extraction")
    if guidance_extraction:
        structured_guidance = rebuild_guidance_with_extracted_commitments(
            structured_guidance,
            guidance_extraction,
            as_of=as_of,
            currency=profile.get("reporting_currency"),
            financial_package=financial_package,
            subject_id=company_id,
            evidence_rows=evidence,
        )
    guidance_comparison = compare_guidance_to_forecast(
        structured_guidance,
        {
            "assumptions": final_base_assumptions,
            "rows": (valuation.get("base_forecast") or {}).get("rows") or [],
        },
        horizon=horizon,
        forecast_currency=profile.get("valuation_currency") or profile.get("reporting_currency"),
        start_year=forecast_start_year,
        fiscal_year_end_month=fiscal_year_end_month,
    )
    structured_guidance["comparability"] = guidance_comparison.get("comparability")
    structured_guidance["comparison"] = guidance_comparison
    structured_guidance["management_quality"] = management_quality
    if guidance_comparison.get("summary", {}).get("unresolved_differences"):
        interventions.append(f"guidance_model_differ_unresolved:{guidance_comparison['summary']['unresolved_differences']}")
    if isinstance(research, dict):
        research["management_guidance_and_accuracy"] = {
            **(research.get("management_guidance_and_accuracy") or {}),
            **summary_for_research(structured_guidance, comparison=guidance_comparison),
        }
    analysis_status = _analysis_status(
        price_available=price_available,
        valuation_refused=bool(valuation.get("refused")),
        point_estimate_justified=point_estimate_justified,
        research=research,
        financial_package=financial_package,
        market=market,
        material_validation_failed=bool(economic_validation.get("material_validation_failures")),
        valuation_refusal_reason=valuation.get("refusal_reason") if valuation.get("refused") else None,
    )
    governance_acquisition = None
    governance_limitations: list[str] = []
    try:
        from ..redflags.governance_fetch import acquire_governance  # pylint: disable=import-outside-toplevel

        governance_acquisition = acquire_governance(
            {
                "ticker": ticker,
                "cik": identity.get("cik"),
                "name": identity.get("name"),
                "is_foreign": bool(identity.get("is_foreign")),
            },
            http=http,
            as_of=as_of,
        )
    except Exception as exc:  # pylint: disable=broad-except
        governance_limitations.append(f"governance_acquisition_unavailable:{type(exc).__name__}")
    result = {
        "milestone": "Generic Research Integration and Valuation Reliability",
        "mode": "unified_generic_analysis",
        "analysis_status": analysis_status,
        "as_of": iso_utc(as_of),
        "ticker": ticker,
        "exchange": exchange or market.get("exchange"),
        "research_depth": depth,
        "horizon_years": horizon,
        "identity": {**identity, "ticker": ticker, "exchange": exchange or market.get("exchange"), "reporting_currency": financial_package["reporting_currency"]},
        "market": market,
        "equibles": equibles_document.get("equibles"),
        "market_data": {
            "provider": market.get("market_data_provider"),
            "price": market.get("price"),
            "currency": market.get("price_currency"),
            "latest_date": market.get("latest_market_date"),
            "recency": market.get("price_recency"),
            "quote_state": market.get("quote_state") or ("ok" if price_available else "unavailable"),
            "fallback_used": market.get("market_data_fallback_used"),
            "attempts": market.get("market_data_attempts") or [],
            "diagnostics": market.get("market_data_diagnostics") or [],
            "unavailable_reason": market.get("price_unavailable_reason"),
        },
        "point_in_time": {"requested_as_of": iso_utc(as_of), "market_retrieved_at": market.get("retrieved_at"), "status": point_in_time_status},
        "financial_package": {k: v for k, v in financial_package.items() if k != "fmp_statements"},
        "financial_data_quality": financial_package["financial_data_quality"],
        "fx_translation": financial_package["fx_translation"],
        "ads_ratio_estimate": ads,
        "profile": profile,
        "share_count_bridge": profile.get("share_count_bridge"),
        "claims": profile["claims"],
        "claim_bounds": claims_bounds,
        "point_estimate_justified": point_estimate_justified,
        "point_estimate_refusal_reasons": point_estimate_refusal_reasons,
        "base_value_per_share_published": valuation.get("base_value_per_share") if point_estimate_justified else None,
        "base_value_per_share_conditional": valuation.get("base_value_per_share"),
        "cost_of_capital": cost_cap,
        "valuation_reliability": valuation_reliability,
        "isolated_factor_valuations": isolated_factor_valuations,
        "peers": peers,
        "peer_economic_intelligence": peer_economic_intelligence,
        "competitive_intelligence": competitive_intelligence,
        "peer_metrics_for_engine": _peer_metrics_for_engine(peers),
        "research": research,
        "research_loop": research_loop_artifact,
        "geopolitical_exposure": geopolitical_exposure,
        "news_evidence_assessment": news_assessment,
        "event_intelligence": event_intelligence,
        "operating_drivers": profile.get("operating_drivers"),
        "operating_kpi_comparison": operating_kpi_comparison,
        "business_driver_assessment": business_driver_assessment,
        "operating_history_summary": {
            "schema": operating_history.get("schema"),
            "available": operating_history.get("available"),
            "document_count": operating_history.get("document_count"),
            "observation_count": operating_history.get("observation_count"),
            "series_count": len(operating_history.get("series") or []),
            "comparable_series_count": sum(1 for row in operating_history.get("series") or [] if row.get("comparable")),
            "conflict_count": len(operating_history.get("conflicts") or []),
            "cutoff_resolution": operating_history.get("cutoff_resolution"),
            "limitations": operating_history.get("limitations"),
            "refusal": operating_history.get("refusal"),
            "cached_excerpt_acquisition": cached_driver_evidence.get("diagnostics"),
        },
        "independent_operating_forecast": independent_operating_forecast,
        "guidance_reconciliation": guidance_reconciliation,
        "capital_allocation": operating_intelligence.get("capital_allocation"),
        "governance": (governance_acquisition or {}).get("governance"),
        "governance_evidence_summary": {
            "available": bool((governance_acquisition or {}).get("governance")),
            "evidence_records": len((governance_acquisition or {}).get("evidence") or {}),
            "limitations": [*((governance_acquisition or {}).get("limitations") or []), *governance_limitations],
        },
        "production_integration": {
            "shared_operating_intelligence_schema": operating_intelligence.get("schema"),
            "independent_forecast_frozen_before_guidance": bool(independent_operating_forecast.get("frozen_before_guidance")),
            "final_adoption_policy": final_adoption,
            "guidance_proposal_available": bool(guidance_driver_proposal.get("available")),
        },
        "accounting_bridge": accounting_bridge,
        "accounting_bridge_verification": accounting_bridge_verification,
        "management_guidance": {
            "available": structured_guidance.get("available"),
            "credibility": structured_guidance.get("credibility"),
            "management_quality": management_quality.get("management_quality"),
            "management_track_record": structured_guidance.get("historical_accuracy"),
            "comparison_summary": guidance_comparison.get("summary"),
            "forward_guidance_by_metric": structured_guidance.get("by_metric"),
            "commitments": structured_guidance.get("commitments"),
            "limitations": structured_guidance.get("limitations"),
        },
        "evidence": evidence,
        "evidence_summary": {
            "total_records": len(evidence),
            "by_kind": {kind: sum(1 for r in evidence if r.get("kind") == kind) for kind in sorted({r.get("kind") for r in evidence})},
            "unique_source_urls": len(source_urls),
            "unique_domains_or_sources": sorted({str(r.get("provider") or "unknown") for r in evidence}),
            "source_urls": source_urls[:120],
        },
        "conditions_report": acquisition["conditions_report"],
        "conditions_context": acquisition["conditions_context"],
        "dependencies": dependencies,
        "disclosed_sensitivities": disclosed_sensitivities,
        "dependency_summary": _dependency_summary(dependencies),
        "dependency_value_impacts": dependency_value_impacts,
        "forecast": {
            "assumptions": final_base_assumptions,
            "assumptions_fixture": assumptions_fixture,
            "ai_proposal": {k: proposal.get(k) for k in ("mode", "call", "payload")} if isinstance(proposal, dict) else {},
            "ai_validation": {k: v for k, v in ai_validation.items() if k != "adversarial_review"},
            "economic_validation": economic_validation,
            "adversarial_review": adversarial,
            "base_forecast": valuation.get("base_forecast"),
            "operating_driver_forecast": driver_forecast,
            "operating_driver_application": driver_apply_meta,
            "guidance_driver_proposal": {
                "available": bool(guidance_driver_proposal.get("available")),
                "basis_kind": guidance_driver_proposal.get("basis_kind"),
                "limitations": guidance_driver_proposal.get("limitations"),
                "refusals": guidance_driver_proposal.get("refusals"),
            },
            "independent_forecast": {
                "available": independent_operating_forecast.get("available"),
                "basis_kind": independent_operating_forecast.get("basis_kind"),
                "forecast_classification": independent_operating_forecast.get("forecast_classification"),
                "is_independent_operating_forecast": independent_operating_forecast.get("is_independent_operating_forecast"),
                "effective_forecast_evidence_freshness": independent_operating_forecast.get("effective_forecast_evidence_freshness"),
                "base_year": independent_operating_forecast.get("base_year"),
                "revenue_growth": independent_operating_forecast.get("revenue_growth"),
                "operating_margin": independent_operating_forecast.get("operating_margin"),
                "confidence": independent_operating_forecast.get("confidence"),
                "reliability": independent_operating_forecast.get("reliability"),
            },
            "guidance_reconciliation": guidance_reconciliation,
            "final_adoption_policy": final_adoption,
        },
        "valuation": valuation,
        "company_scenarios": company_scenario_bundle,
        "market_counterthesis": market_counterthesis,
        "valuation_model": {
            "methods": valuation.get("methods"),
            "method_combination": valuation.get("method_combination"),
            "scenarios": scenarios,
            "company_scenarios": company_scenario_bundle.get("scenarios") or {},
            "scenario_semantics": {
                "shared_macro_scenarios_are_factor_direction_not_company_level_bear_bull": True,
                "company_outcomes_by_scenario": {sid: row.get("company_outcome_class") for sid, row in scenarios.items()},
                "company_specific_scenario_ids": [sid for sid, row in scenarios.items() if row.get("is_company_specific")],
                "isolated_factor_sensitivities_are_separate_from_full_company_scenarios": True,
                "isolated_factor_valuations_artifact_field": "isolated_factor_valuations",
            },
            "market_counterthesis": market_counterthesis,
            "sensitivities": valuation.get("sensitivity"),
            "driver_contributions": valuation.get("driver_contributions"),
            "terminal_value_dependence": valuation.get("terminal_value_dependence"),
            "reverse_dcf": valuation.get("reverse_dcf"),
            "market_implied": valuation.get("market_implied"),
            "uncertainty_confidence": confidence,
            "valuation_range": valuation_range,
            "investment_attractiveness": {
                "base_upside_downside_pct": valuation.get("base_upside_downside_pct"),
                "bear_upside_downside_pct": scenarios.get("bear", {}).get("upside_downside_pct"),
                "bull_upside_downside_pct": scenarios.get("bull", {}).get("upside_downside_pct"),
                "external_target": (external_comparison.get("difference") or {}).get("external_target_consensus"),
                "internal_vs_external_pct": (external_comparison.get("difference") or {}).get("internal_vs_external_pct"),
                "note": "Attractiveness is reported separately from confidence/data/model quality and business risk.",
            },
        },
        "frozen_valuation": frozen,
        "freeze_order": {"internal_frozen_at": frozen_at, "frozen_before_external": True, "original_freeze_claim": "internal valuation frozen before external analyst retrieval in this run"},
        "external_analyst_comparison": {
            "raw": external_raw,
            "comparison": external_comparison,
            "retrieved_after_internal_freeze": True,
            "note": "Internal valuation was frozen before external analyst data were fetched; external targets never mutate frozen internal value.",
        },
        "ai_stability": stability,
        "confidence": confidence,
        "eligibility": eligibility,
        "ai_usage": ai_usage,
        "cache": {
            "cache_root": str(cache_root),
            "pre_existing_files": pre_existing,
            "created_files": len([p for p in cache_root.rglob("*") if p.is_file()]),
            "http_metrics_totals": http_metrics.get("totals"),
            "http_provider_metrics": http_metrics.get("providers"),
            "warm_or_cold": "cold_empty" if not pre_existing else "warm_or_prepopulated",
        },
        "interventions": interventions,
        "limitations": list(
            dict.fromkeys(
                [
                    *((financial_package["financial_data_quality"] or {}).get("warnings", [])),
                    *(claims_bounds.get("refusal_reasons", [])),
                    "Country risk premium exposure uses domicile as a single-country fallback unless stated otherwise; production revenue/asset geography mapping is not yet automated.",
                    "AI forecast assumptions are structurally and economically validated but remain analyst-reviewable estimates; adversarial challenges and stability dispersion widen uncertainty rather than guarantee correctness.",
                    "Generic pipeline currently supports operating companies with positive historical operating income; bank/REIT/insurer/negative-margin turnarounds are explicitly refused pending specialized assumption acquisition.",
                    "External analyst targets are consensus context only and are not used to change internal assumptions.",
                ]
            )
        ),
        "report_context": {
            "archetype": archetype,
            "horizon_years": horizon,
            "research_depth": depth,
        },
    }
    result["identity"] = {**identity, "ticker": ticker, "exchange": exchange or market.get("exchange"), "reporting_currency": financial_package["reporting_currency"]}
    translation_treatment = assess_translation_treatment(
        identity=result["identity"],
        market=market,
        financial_package=financial_package,
        valuation=valuation,
        profile=profile,
        document=result,
    )
    result["translation_treatment"] = translation_treatment
    _integrate_redflags(result)
    # One deterministic adversarial validation serves both confidence scoring and eligibility
    # (including cached legacy reviews lacking a validated result); never raw severity.
    adversarial_validation = _deterministic_adversarial_validation(
        adversarial,
        evidence_by_id=evidence_by_id,
        assumptions=final_base_assumptions,
        actuals=profile.get("actuals"),
        economic_validation=economic_validation,
    )
    if adversarial.get("validation") is not adversarial_validation:
        adversarial["validation"] = adversarial_validation
        interventions.append("adversarial_validation_computed_deterministically_once_for_scoring_and_eligibility")
    confidence = _confidence_and_uncertainty(
        profile=profile,
        financial_package=financial_package,
        research=research,
        peers=peers,
        dependencies=dependencies,
        valuation=valuation,
        economic_validation=economic_validation,
        adversarial=adversarial,
        claims_bounds=claims_bounds,
        stability=stability,
        market=market,
        redflag_consequences=result["redflag_consequences"],
        translation_treatment=translation_treatment,
    )
    eligibility_provenance, translation_treatment = build_eligibility_provenance(
        profile=profile,
        financial_package=financial_package,
        market=market,
        valuation=valuation,
        document=result,
    )
    eligibility = assess_eligibility(
        evidence_count=len(evidence),
        research=research,
        financial_data_quality=financial_package["financial_data_quality"],
        valuation=valuation,
        claims_bounds=claims_bounds,
        economic_validation=economic_validation,
        adversarial=adversarial,
        peers=peers,
        confidence=confidence,
        stability=stability,
        provenance=eligibility_provenance,
        redflag_consequences=result["redflag_consequences"],
        forecast_reconciliation=guidance_reconciliation,
        forecast_adoption_policy=final_adoption,
        evidence_by_id=evidence_by_id,
        assumptions=final_base_assumptions,
        actuals=profile.get("actuals"),
        forecast={"warnings": list(economic_validation.get("warnings") or [])},
        adversarial_validation=adversarial_validation,
    )
    result["translation_treatment"] = translation_treatment
    result["accounting_bridge"] = accounting_bridge
    if accounting_bridge.get("reliability_cap") == "partial":
        # Explicitly limit valuation reliability when industry investment could not be fully reconstructed.
        existing = list(confidence.get("reasons", []))
        existing.append("accounting_bridge_limitation:" + str(accounting_bridge.get("limitation") or accounting_bridge.get("archetype")))
        confidence["reasons"] = list(dict.fromkeys(existing))
        if confidence.get("confidence_label") == "high":
            confidence["confidence_label"] = "medium"
    result["confidence"] = confidence
    result["eligibility"] = eligibility
    result["analytical_validity"] = eligibility.get("analytical_validity")
    result["valuation_model"]["uncertainty_confidence"] = confidence
    _apply_publication_gate(result)
    return result
