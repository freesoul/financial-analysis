"""Canonical company-research outcomes shared by planning, execution and reporting.

An analysis file is not the same thing as completed research.  This module turns raw
analysis evidence into one explicit outcome plus its structured blockers so refresh
selection and report readiness do not depend on keyword scanning or container presence.
No external calls or mutations happen here.
"""

from __future__ import annotations

from ..coercion import as_text

OUTCOMES = (
    "excluded",
    "missing",
    "failed",
    "statements_only",
    "incomplete",
    "refused",
    "diagnostic",
    "published",
    "allocation_eligible",
)
STAGE_NAMES = (
    "identity",
    "market",
    "financial_statements",
    "research",
    "valuation",
    "red_flags",
    "peers",
    "dependencies",
    "management_governance",
    "guidance",
)
TRIAGE_OUTCOMES = {"refused", "diagnostic", "published"}


def _mapping(value) -> dict:
    return value if isinstance(value, dict) else {}


def _list(value) -> list:
    return list(value) if isinstance(value, (list, tuple)) else []


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _dependency_review_present(value) -> bool:
    """Structured dependency review output, not a bare container/flag."""
    if isinstance(value, list):
        return bool(value)
    if not isinstance(value, dict):
        return False
    for key in ("dependencies", "dependency_rows", "edges", "accepted_edges"):
        if isinstance(value.get(key), list):
            return True
    coverage = value.get("coverage")
    if isinstance(coverage, dict) and coverage:
        return True
    deep_review = value.get("deep_review")
    if isinstance(deep_review, dict) and deep_review:
        return True
    review = value.get("review") or value.get("assessment")
    return isinstance(review, dict) and bool(review)


def _red_flag_assessment_present(value) -> bool:
    """Recognised red-flag assessment structure; empty findings still count as assessed."""
    if isinstance(value, list):
        return True
    if not isinstance(value, dict):
        return False
    return any(key in value for key in ("items", "flags", "red_flags", "findings", "claims", "assessment", "status", "reviewed"))


def _business_assessment_present(value) -> bool:
    if isinstance(value, list):
        return bool(value)
    if not isinstance(value, dict):
        return False
    return any(as_text(item) for item in value.values())


def stage_presence(analysis: dict | None) -> tuple[list[str], list[str]]:
    """Return substantive stage presence, not merely non-empty metadata containers."""
    if not isinstance(analysis, dict):
        return [], list(STAGE_NAMES)
    research = _mapping(analysis.get("research"))
    package = _mapping(analysis.get("financial_package"))
    market = _mapping(analysis.get("market"))
    valuation = _mapping(analysis.get("valuation"))
    inputs = _mapping(package.get("company_inputs")) or _mapping(analysis.get("company_inputs"))
    actuals = _mapping(inputs.get("actuals"))
    has_statements = bool(actuals or inputs.get("history") or inputs.get("facts") or package.get("statement_observations") or analysis.get("company_inputs"))
    has_quote = any(_number(market.get(field)) for field in ("price", "current_price", "price_value", "last_price"))
    has_valuation = bool(
        any(_number(valuation.get(field)) or valuation.get(field) is not None for field in ("base_value_per_share", "value_per_share", "base_value", "enterprise_value", "value"))
        or _list(valuation.get("methods"))
        or valuation.get("missing_information")
        or valuation.get("unresolved_claims")
        or valuation.get("valuation_status")
        or valuation.get("refusal_reason")
        or _list(valuation.get("missing_inputs"))
    )
    checks = {
        "identity": bool(analysis.get("identity")),
        "market": has_quote,
        "financial_statements": has_statements,
        "research": bool(research) and any(key not in {"red_flags", "ai_red_flag_claims"} and bool(value) for key, value in research.items()),
        "valuation": has_valuation,
        "red_flags": _red_flag_assessment_present(analysis.get("red_flags") or research.get("red_flags") or research.get("ai_red_flag_claims")),
        "peers": bool(analysis.get("peers") or analysis.get("peer_metrics_for_engine")),
        "dependencies": _dependency_review_present(analysis.get("dependencies")) or _dependency_review_present(analysis.get("dependency_summary")),
        "management_governance": bool(research.get("management_and_governance")),
        "guidance": bool(research.get("management_guidance_and_accuracy") or analysis.get("guidance")),
    }
    present = [name for name in STAGE_NAMES if checks.get(name)]
    return present, [name for name in STAGE_NAMES if not checks.get(name)]


def _blockers(analysis: dict) -> list[dict]:
    eligibility = _mapping(analysis.get("eligibility"))
    valuation = _mapping(analysis.get("valuation"))
    research = _mapping(analysis.get("research"))
    rows: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def add(code, category="evidence_gap", detail=None, evidence=None):
        code = as_text(code) or "unresolved_research_blocker"
        if (code, str(detail or "")) in seen:
            return
        seen.add((code, str(detail or "")))
        rows.append({"code": code, "category": as_text(category) or "evidence_gap", "detail": detail, "minimum_additional_evidence": _list(evidence)})

    for blocker in _list(eligibility.get("blocker_explanations")):
        if isinstance(blocker, dict):
            add(blocker.get("code"), blocker.get("category"), blocker.get("summary") or blocker.get("why_it_blocks"), blocker.get("minimum_additional_evidence"))
    flags = _list(eligibility.get("flags"))
    for flag in flags:
        add(flag, "allocation_or_publication_gate")
    for key in ("missing_information", "unresolved_claims", "missing_inputs"):
        for item in _list(valuation.get(key)):
            add(item, "missing_valuation_input")
    for key in ("missing_inputs", "refused_reason", "failure_reason"):
        if as_text(valuation.get(key)):
            add(valuation.get(key), "missing_valuation_input")
    for item in _list(research.get("blocker_explanations")):
        if isinstance(item, dict):
            add(item.get("code"), item.get("category"), item.get("summary"), item.get("minimum_additional_evidence"))
    return rows


def derive_outcome(
    analysis: dict | None,
    *,
    acquisition_kind: str | None = None,
    limitation: str | None = None,
    identity_status: str | None = None,
    publication: dict | None = None,
) -> dict:
    """Derive one mutually exclusive outcome and additive publication diagnostics."""
    from .expected_returns import valuation_publication

    present, missing = stage_presence(analysis)
    publication = publication or (
        valuation_publication(analysis)
        if isinstance(analysis, dict)
        else {"publishable": False, "withheld": False, "status": "no_valuation", "reason": "no_analysis"}
    )
    eligibility = _mapping((analysis or {}).get("eligibility"))
    allocation_eligible = bool(publication.get("publishable") and eligibility.get("eligible_for_valuation_driven_allocation") is True)
    outcome = "incomplete"
    next_action = "complete_research"
    if identity_status == "conflict":
        outcome = "failed"
        next_action = "verify_issuer_identity"
    elif not isinstance(analysis, dict):
        outcome = "failed"
        next_action = "resolve_acquisition_failure"
    elif as_text((analysis or {}).get("mode")).casefold() == "statements_only" or as_text(acquisition_kind).casefold() == "statements_only":
        outcome = "statements_only"
        next_action = "complete_research"
    elif allocation_eligible:
        outcome = "allocation_eligible"
        next_action = None
    elif publication.get("publishable"):
        outcome = "published"
        next_action = "resolve_allocation_blockers"
    elif publication.get("withheld"):
        outcome = "diagnostic" if publication.get("has_valuation_calculation") else "refused"
        next_action = "resolve_publication_blockers" if outcome == "diagnostic" else "source_missing_valuation_inputs"
    elif publication.get("status") == "no_valuation" and (
        publication.get("has_valuation_calculation")
        or (analysis or {}).get("valuation")
        or any(term in " ".join(_list((analysis or {}).get("limitations"))).casefold() for term in ("refused", "template_refused", "specialized"))
    ):
        outcome = "diagnostic" if publication.get("has_valuation_calculation") else "refused"
        next_action = "source_missing_valuation_inputs"
    blockers = _blockers(analysis or {})
    if any("manual_review" in str(row.get("code")) for row in blockers) and outcome in {"refused", "diagnostic"}:
        next_action = "manual_review"
    if limitation and not blockers:
        blockers.append({"code": "acquisition_or_research_limitation", "category": "evidence_gap", "detail": limitation, "minimum_additional_evidence": []})
    return {
        "outcome": outcome,
        "research_complete": outcome in {"published", "allocation_eligible"},
        "publishable": bool(publication.get("publishable")),
        "withheld": bool(publication.get("withheld")),
        "allocation_eligible": allocation_eligible,
        "publication_status": publication.get("status"),
        "publication_reason": publication.get("reason"),
        "publication_evidence": publication,
        "present_stages": present,
        "missing_stages": missing,
        "blockers": blockers,
        "secondary_blockers": blockers[1:],
        "next_action": next_action,
        "triage_required": outcome in TRIAGE_OUTCOMES or identity_status == "conflict",
        "paid_research_useful": outcome in {"statements_only", "incomplete"} and identity_status != "conflict",
    }


def assessment_outcome(assessment: dict | None) -> dict:
    """Outcome for an already assessed security, preserving its richer blocker evidence."""
    assessment = _mapping(assessment)
    publication = _mapping(assessment.get("publication_evidence"))
    eligibility = _mapping(assessment.get("eligibility"))
    lifecycle = _mapping(assessment.get("return_lifecycle"))
    if not assessment:
        return derive_outcome(None)
    stored_outcome = as_text(assessment.get("research_outcome"))
    if stored_outcome in OUTCOMES:
        outcome = stored_outcome
        if outcome == "published" and eligibility.get("eligible_for_valuation_driven_allocation") is True:
            outcome = "allocation_eligible"
    elif assessment.get("research_eligible") is False or lifecycle.get("excluded_from_research"):
        outcome = "excluded"
    elif not lifecycle.get("research_observations_available"):
        outcome = "failed" if assessment.get("status") == "insufficient_evidence" else "missing"
    elif publication.get("publishable") and eligibility.get("eligible_for_valuation_driven_allocation") is True:
        outcome = "allocation_eligible"
    elif publication.get("publishable"):
        outcome = "published"
    elif publication.get("withheld"):
        outcome = "diagnostic" if publication.get("has_valuation_calculation") else "refused"
    else:
        outcome = "refused" if assessment.get("publication_evidence", {}).get("reason") not in {None, "no_valuation_calculation"} else "incomplete"
    blockers = []
    for item in _list(assessment.get("blocker_explanations")):
        if isinstance(item, dict):
            blockers.append(
                {
                    "code": item.get("code"),
                    "category": item.get("category"),
                    "detail": item.get("summary") or item.get("why_it_blocks"),
                    "minimum_additional_evidence": _list(item.get("minimum_additional_evidence")),
                }
            )
    return {
        "outcome": outcome,
        "research_complete": outcome in {"published", "allocation_eligible"},
        "publishable": bool(publication.get("publishable")),
        "withheld": bool(publication.get("withheld")),
        "allocation_eligible": eligibility.get("eligible_for_valuation_driven_allocation") is True,
        "publication_status": publication.get("status"),
        "publication_reason": publication.get("reason"),
        "publication_evidence": publication,
        "blockers": blockers,
        "secondary_blockers": blockers[1:],
        "next_action": "manual_review" if any("manual_review" in str(row.get("code")) for row in blockers) else None,
        "triage_required": outcome in TRIAGE_OUTCOMES,
    }


OUTCOME_FIELDS = (
    "outcome",
    "research_complete",
    "publishable",
    "withheld",
    "allocation_eligible",
    "publication_status",
    "publication_reason",
    "publication_evidence",
    "present_stages",
    "missing_stages",
    "blockers",
    "secondary_blockers",
    "next_action",
    "triage_required",
)

DEPTHS = ("quick", "standard", "deep")
DEPTH_LEVELS = {depth: index for index, depth in enumerate(DEPTHS, start=1)}
POLICY_CONTRACT_VERSION = "research_coverage_contract_v2"


def depth_rank(value: str | None) -> int:
    """Numeric ordering for quick/standard/deep; empty/unknown ranks zero."""
    return DEPTH_LEVELS.get(as_text(value).casefold(), 0)


def _quick_baseline(analysis: dict, publication: dict) -> tuple[bool, list[str]]:
    """Minimum useful company-research package; a requested tier is never proof it exists."""
    missing: list[str] = []
    identity = _mapping(analysis.get("identity"))
    if not (as_text(identity.get("name") or identity.get("legal_name") or identity.get("company_name")) and as_text(identity.get("ticker") or analysis.get("ticker"))):
        missing.append("identified_company")
    package = _mapping(analysis.get("financial_package"))
    inputs = _mapping(package.get("company_inputs")) or _mapping(analysis.get("company_inputs"))
    actuals = _mapping(inputs.get("actuals"))
    if not (actuals or _list(inputs.get("history")) or inputs.get("facts") or package.get("actuals")):
        missing.append("usable_financials")
    research = _mapping(analysis.get("research"))
    has_business = _business_assessment_present(research.get("business") or research.get("business_model"))
    has_risk = _red_flag_assessment_present(analysis.get("red_flags") or research.get("red_flags") or research.get("ai_red_flag_claims"))
    if not (has_business and has_risk):
        missing.append("business_and_risk_assessment")
    if not (_dependency_review_present(analysis.get("dependencies")) or _dependency_review_present(analysis.get("dependency_summary"))):
        missing.append("direct_dependency_review")
    valuation = _mapping(analysis.get("valuation"))
    has_attempt = bool(
        publication.get("has_valuation_calculation")
        or publication.get("status") in {"publishable", "withheld"}
        or any(valuation.get(key) for key in ("missing_information", "unresolved_claims", "missing_inputs", "refusal_reason", "valuation_status"))
    )
    if not has_attempt:
        missing.append("valuation_attempt_or_supported_refusal")
    if as_text(analysis.get("mode")).casefold() == "statements_only":
        missing.append("statements_only_is_not_company_research")
    return not missing, missing


def achieved_depth(analysis: dict | None) -> dict:
    """Evidence-based achieved depth; metadata/debug fields cannot satisfy it."""
    if not isinstance(analysis, dict):
        return {"achieved_depth": None, "missing_requirements": ["identified_company", "usable_financials", "business_and_risk_assessment", "direct_dependency_review", "valuation_attempt_or_supported_refusal"], "evidence": {}}
    from .expected_returns import valuation_publication

    publication = valuation_publication(analysis)
    quick_ok, missing = _quick_baseline(analysis, publication)
    if not quick_ok:
        return {"achieved_depth": None, "missing_requirements": missing, "evidence": {"valuation_attempt": bool(publication.get("has_valuation_calculation"))}}
    present, _ = stage_presence(analysis)
    broader = [stage for stage in ("peers", "management_governance", "guidance") if stage in present]
    standard_ok = len(broader) >= 2 and (
        as_text(analysis.get("research_depth")).casefold() in {"standard", "deep"} or len(broader) == 3
    )
    if not standard_ok:
        return {"achieved_depth": "quick", "missing_requirements": ["broader_evidence", *[stage for stage in ("peers", "management_governance", "guidance") if stage not in present]], "evidence": {"broader_stages": broader}}
    dependencies = _mapping(analysis.get("dependencies"))
    deep_review = _mapping(dependencies.get("deep_review")) or _mapping(analysis.get("dependency_deep_review"))
    deep_ok = bool(deep_review.get("performed") is True and isinstance(deep_review.get("stopping_reasons"), list) and deep_review["stopping_reasons"])
    if not deep_ok:
        return {"achieved_depth": "standard", "missing_requirements": ["dependency_deep_review", "stopping_reasons"], "evidence": {"broader_stages": broader}}
    return {"achieved_depth": "deep", "missing_requirements": [], "evidence": {"broader_stages": broader, "dependency_deep_review": deep_review}}


def coverage_contract(
    analysis: dict | None,
    *,
    target_depth: str,
    identity_status: str | None = None,
    outcome_info: dict | None = None,
) -> dict:
    """Return achieved depth, target, independent coverage status and default coverage action."""
    achieved_info = achieved_depth(analysis)
    achieved = achieved_info["achieved_depth"]
    outcome = (outcome_info or {}).get("outcome") if isinstance(outcome_info, dict) else None
    if not outcome:
        outcome = derive_outcome(analysis, identity_status=identity_status).get("outcome")
    blocked = identity_status == "conflict"
    if blocked:
        status, action = "blocked", "resolve_blocker"
    elif target_depth is None:
        status, action = ("uncovered", "first_analysis") if achieved is None else ("target_met", "reuse")
    elif achieved is None:
        status, action = "uncovered", ("resolve_blocker" if outcome == "excluded" else "first_analysis")
    elif depth_rank(achieved) < depth_rank(target_depth):
        if outcome in {"refused", "diagnostic"}:
            status, action = "baseline_complete_upgrade_pending", "resolve_blocker"
        else:
            status, action = "baseline_complete_upgrade_pending", "upgrade"
    else:
        status, action = "target_met", "reuse"
    return {
        "coverage_contract_version": POLICY_CONTRACT_VERSION,
        "target_depth": target_depth,
        "achieved_depth": achieved,
        "coverage_status": status,
        "coverage_action": action,
        "missing_requirements": achieved_info.get("missing_requirements") or [],
        "evidence": achieved_info.get("evidence") or {},
    }


def outcome_fields(derived: dict) -> dict:
    """Stable flattening used by plan rows, execution rows and reports."""
    fields = {f"research_{name}" if name == "outcome" else name: derived.get(name) for name in OUTCOME_FIELDS}
    return fields


__all__ = [
    "DEPTHS",
    "DEPTH_LEVELS",
    "OUTCOMES",
    "POLICY_CONTRACT_VERSION",
    "STAGE_NAMES",
    "TRIAGE_OUTCOMES",
    "achieved_depth",
    "assessment_outcome",
    "coverage_contract",
    "depth_rank",
    "derive_outcome",
    "outcome_fields",
    "stage_presence",
]
