# pylint: disable=cell-var-from-loop,consider-using-enumerate,expression-not-assigned,import-outside-toplevel,line-too-long,missing-function-docstring,redefined-outer-name,too-many-arguments,too-many-branches,too-many-locals,too-many-return-statements,too-many-statements,unused-argument,use-maxsplit-arg
"""Milestone 7.3A-3 — action-specific eligibility and red-flag calibration.

Two responsibilities, both deliberately conservative:

* :func:`calibrate_findings` builds a private breakdown of red-flag findings by rule, severity,
  industry, confidence and affected NAV so an analyst can see which rules fire unusually often and
  whether that reflects real economic risk, industry characteristics, missing evidence, historical
  events or false positives.  It never lowers a threshold.
* :func:`action_permissions` maps the assessment + red-flag + valuation-eligibility state to an
  explicit permission per action (maintain, increase, open, reduce for risk, valuation-driven
  optimize, ...).  Missing evidence never grants a purchase permission; manual-review status never
  forces a sale; and a model cannot clear its own critical finding.

Dated analyst-review decisions (:mod:`research_decisions`) may upgrade a specific action, but the
upgrade is explicit, evidence-linked, expiring and cannot override a hard constraint or a
restricted/inaccessible holding.
"""

from __future__ import annotations

ACTIONS = (
    "portfolio_risk_analysis",
    "existing_position_assessment",
    "maintain_existing_position",
    "increase_existing_position",
    "open_new_position",
    "reduce_for_risk_management",
    "valuation_driven_optimization",
    "mandatory_manual_review",
    "restricted_or_inaccessible",
)

PERMITTED = "permitted"
PERMITTED_WITH_CONDITIONS = "permitted_with_conditions"
BLOCKED = "blocked"
REQUIRES_REVIEW = "requires_manual_review"
_RANK = {PERMITTED: 0, PERMITTED_WITH_CONDITIONS: 1, REQUIRES_REVIEW: 2, BLOCKED: 3}


def _num(value):
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _finding_value(finding: dict) -> float | None:
    for key in ("affected_nav", "nav", "value_base", "exposure_value_base"):
        value = _num(finding.get(key))
        if value is not None:
            return value
    return None


def calibrate_findings(issuers: list[dict], per_issuer: dict[str, dict], *, total_nav: float | None = None, eligible_nav: float | None = None) -> dict:
    """Private breakdown of findings by rule, severity, industry, confidence and affected NAV."""
    by_rule: dict[str, dict] = {}
    by_severity: dict[str, int] = {}
    by_industry: dict[str, dict] = {}
    by_status: dict[str, int] = {}
    by_confidence: dict[str, int] = {}
    industry_of = {issuer.get("issuer_id"): (issuer.get("sector") or "Unknown") for issuer in issuers}
    assessed_issuer_ids = {iid for iid, item in per_issuer.items() if (item.get("assessment") or {}).get("unassessed") is False}
    for issuer in issuers:
        issuer_id = issuer.get("issuer_id")
        item = per_issuer.get(issuer_id) or {}
        nav = _num(item.get("nav"))
        industry = industry_of.get(issuer_id) or "Unknown"
        industry_bucket = by_industry.setdefault(industry, {"issuers": 0, "assessed_issuers": 0, "actionable": 0, "unknown": 0, "nav": 0.0, "findings": 0})
        industry_bucket["issuers"] += 1
        if issuer_id in assessed_issuer_ids:
            industry_bucket["assessed_issuers"] += 1
        for finding in item.get("findings") or []:
            rule = str(finding.get("rule_id") or "unknown")
            status = str(finding.get("status") or "unknown")
            severity = str(finding.get("severity") or "none")
            confidence = str(finding.get("confidence") or "unknown")
            by_status[status] = by_status.get(status, 0) + 1
            by_severity[severity] = by_severity.get(severity, 0) + 1
            by_confidence[confidence] = by_confidence.get(confidence, 0) + 1
            industry_bucket["findings"] += 1
            if status in {"warning", "serious", "critical"}:
                industry_bucket["actionable"] += 1
            if status == "unknown":
                industry_bucket["unknown"] += 1
            rule_bucket = by_rule.setdefault(
                rule,
                {
                    "rule_id": rule,
                    "total": 0,
                    "clear": 0,
                    "unknown": 0,
                    "actionable": 0,
                    "serious_or_critical": 0,
                    "severities": {},
                    "industries": {},
                    "confidence": {},
                    "affected_issuers": set(),
                    "affected_nav": 0.0,
                    "category": finding.get("category"),
                },
            )
            rule_bucket["total"] += 1
            rule_bucket["severities"][severity] = rule_bucket["severities"].get(severity, 0) + 1
            rule_bucket["industries"][industry] = rule_bucket["industries"].get(industry, 0) + 1
            rule_bucket["confidence"][confidence] = rule_bucket["confidence"].get(confidence, 0) + 1
            if status == "clear":
                rule_bucket["clear"] += 1
            elif status == "unknown":
                rule_bucket["unknown"] += 1
            elif status in {"warning", "serious", "critical"}:
                rule_bucket["actionable"] += 1
            if status in {"serious", "critical"}:
                rule_bucket["serious_or_critical"] += 1
            if status != "clear" and nav and issuer_id not in rule_bucket["affected_issuers"]:
                rule_bucket["affected_nav"] += nav
            rule_bucket["affected_issuers"].add(issuer_id)
    # Industry-level NAV attribution: an issuer's NAV is counted once per industry bucket it belongs to.
    for issuer in issuers:
        issue_item = per_issuer.get(issuer.get("issuer_id")) or {}
        industry = industry_of.get(issuer.get("issuer_id")) or "Unknown"
        nav = _num(issue_item.get("nav")) or 0.0
        if (issue_item.get("assessment") or {}).get("highest_severity") in {"high", "critical"}:
            pass
        by_industry[industry]["nav"] += nav if issuer.get("research_eligible") else 0.0
    actionable_total = by_status.get("warning", 0) + by_status.get("serious", 0) + by_status.get("critical", 0)
    suspects = []
    for bucket in by_rule.values():
        bucket["affected_issuers"] = len(bucket["affected_issuers"])
        if bucket["total"] < 2:
            continue
        unknown_share = bucket["unknown"] / bucket["total"]
        clear_share = bucket["clear"] / bucket["total"]
        bucket["unknown_share"] = round(unknown_share, 4)
        bucket["clear_share"] = round(clear_share, 4)
        bucket["actionable_share"] = round(bucket["actionable"] / bucket["total"], 4)
        # Classify the possible cause of a frequently-firing rule. This is diagnostic only.
        if unknown_share >= 0.5:
            bucket["likely_cause"] = "missing_evidence"
        elif bucket["actionable"] and bucket["serious_or_critical"] == 0 and clear_share < 0.3:
            bucket["likely_cause"] = "industry_characteristic_or_loose_threshold"
            suspects.append(bucket["rule_id"])
        elif bucket["serious_or_critical"]:
            bucket["likely_cause"] = "real_economic_risk"
        else:
            bucket["likely_cause"] = "monitoring"
    # A rule that fires on most assessed issuers with no serious finding is worth a calibrated review.
    assessed_count = max(1, len(assessed_issuer_ids))
    frequent_rules = sorted(
        [
            {
                "rule_id": bucket["rule_id"],
                "assessed_issuer_coverage": round(bucket["affected_issuers"] / assessed_count, 4),
                "actionable": bucket["actionable"],
                "unknown": bucket["unknown"],
                "likely_cause": bucket["likely_cause"],
            }
            for bucket in by_rule.values()
            if bucket["affected_issuers"] / assessed_count >= 0.8 and bucket["total"] >= 3
        ],
        key=lambda row: (row["actionable"], row["assessed_issuer_coverage"]),
        reverse=True,
    )
    for industry_bucket in by_industry.values():
        industry_bucket["nav"] = round(industry_bucket["nav"], 2)
    return {
        "by_rule": dict(sorted(by_rule.items(), key=lambda item: (item[1]["actionable"], item[1]["total"]), reverse=True)),
        "by_severity": by_severity,
        "by_status": by_status,
        "by_confidence": by_confidence,
        "by_industry": dict(sorted(by_industry.items(), key=lambda item: item[1]["nav"], reverse=True)),
        "actionable_total": actionable_total,
        "unknown_total": by_status.get("unknown", 0),
        "frequently_triggered_rules": frequent_rules,
        "threshold_review_candidates": suspects,
        "assessed_issuers": len(assessed_issuer_ids),
        "unknown_share_of_findings": round(by_status.get("unknown", 0) / max(1, sum(by_status.values())), 4),
        "total_nav": total_nav,
        "research_eligible_nav": eligible_nav,
        "thresholds_lowered": False,
        "note": (
            "Diagnostic breakdown only. Thresholds are not lowered to raise eligibility; frequently-triggered "
            "rules are surfaced for independent review, distinguishing real risk from industry characteristics "
            "and missing evidence."
        ),
    }


def _worst(*states: str) -> str:
    result = PERMITTED
    for state in states:
        if _RANK.get(state, 0) > _RANK[result]:
            result = state
    return result


def _findings_block(findings: list[dict]) -> dict:
    critical = [f for f in findings if str(f.get("status")) == "critical"]
    serious = [f for f in findings if str(f.get("status")) == "serious"]
    return {"critical": critical, "serious": serious}


def action_permissions(
    assessment: dict,
    *,
    restricted: bool = False,
    decisions: list[dict] | None = None,
    review_overrides: list[dict] | None = None,
) -> dict:
    """Map the assessment state to an explicit permission per action.

    ``review_overrides`` are dated analyst-review decisions (see ``research_decisions``). They may
    upgrade a purchase-related action for a specific issuer, must be evidence-linked and unexpired,
    and can never downgrade restricted/inaccessible holdings or override hard constraints.
    """
    components = assessment.get("components") or {}
    eligibility = assessment.get("eligibility") or {}
    red_flags = components.get("red_flags") or {}
    critical_findings = red_flags.get("critical") if isinstance(red_flags.get("critical"), list) else None
    rf_state = red_flags.get("state")
    purchase_eligibility = str(red_flags.get("purchase_eligibility") or "").casefold() or None
    valuation_available = bool(eligibility.get("valuation_available"))
    redflag_manual_review = purchase_eligibility in {"manual_review", "blocked"}
    manual_review = bool(eligibility.get("manual_review_required")) or redflag_manual_review
    unassessed = rf_state == "unavailable" and (assessment.get("status") == "insufficient_evidence" or assessment.get("reason"))
    unassessed = unassessed or purchase_eligibility in {"unassessed", "insufficient_evidence"}
    assessed_but_partial = rf_state == "partial" or purchase_eligibility == "partial_coverage"
    has_critical = bool(critical_findings) or bool(red_flags.get("serious_governance_findings")) or purchase_eligibility == "blocked"
    expected = assessment.get("expected_return_bounded") or {}
    expected_available = bool(expected.get("available")) and expected.get("expected_return") is not None

    # WP7 (Milestone 7.5.6): structured blocker explanations carried from eligibility assessment.
    # Publication permission and allocation eligibility remain distinct decision dimensions.
    structured_blockers = [b for b in (eligibility.get("blocker_explanations") or []) if isinstance(b, dict)] if isinstance(eligibility.get("blocker_explanations"), list) else []
    _action_decisions = {
        "portfolio_risk_analysis": {"risk_analysis"},
        "existing_position_assessment": {"risk_analysis", "manual_review", "publication"},
        "maintain_existing_position": {"manual_review"},
        "increase_existing_position": {"allocation", "publication", "expected_return", "manual_review"},
        "open_new_position": {"allocation", "publication", "expected_return", "manual_review"},
        "valuation_driven_optimization": {"allocation", "publication", "expected_return"},
        "mandatory_manual_review": {"manual_review"},
        "restricted_or_inaccessible": {"allocation", "manual_review"},
    }

    def _relevant_blockers(action: str) -> list[dict]:
        decisions = _action_decisions.get(action, set())
        return [b for b in structured_blockers if set(b.get("affected_decisions") or []) & decisions]

    if restricted:
        structured_blockers = [
            *structured_blockers,
            {
                "code": "restricted_or_inaccessible_holding",
                "category": "other",
                "summary": "Holding is restricted/inaccessible.",
                "why_it_blocks": "Restricted holdings may be assessed and maintained but are never funding sources and are excluded from optimization.",
                "minimum_additional_evidence": ["the holding becoming unrestricted/accessible (explicit tradability confirmation)"],
                "affected_decisions": ["allocation", "manual_review"],
            },
        ]

    def _minimum_for(action: str) -> list:
        minimum: list = []
        for blocker in _relevant_blockers(action):
            for item in blocker.get("minimum_additional_evidence") or []:
                if item not in minimum:
                    minimum.append(item)
        return minimum

    # Base permissions before overrides.
    perms: dict[str, dict] = {}

    def set_perm(action: str, state: str, reason: str) -> None:
        perm: dict = {"permission": state, "reason": reason}
        if state != PERMITTED:
            perm["blocker_explanations"] = _relevant_blockers(action)
            perm["minimum_additional_evidence"] = _minimum_for(action)
        perms[action] = perm

    if restricted:
        for action in ACTIONS:
            set_perm(action, BLOCKED, "holding is restricted/inaccessible; it may be assessed and maintained but is never a funding source and is excluded from optimization.")
        set_perm("maintain_existing_position", PERMITTED_WITH_CONDITIONS, "restricted holding may be held; no action available.")
        set_perm("restricted_or_inaccessible", BLOCKED, "explicitly flagged as restricted/inaccessible.")
        return {
            "actions": perms,
            "restricted": True,
            "blocker_explanations": structured_blockers,
            "minimum_additional_evidence": _minimum_for("increase_existing_position"),
            "note": "Restricted/inaccessible holdings are never funding sources and never optimized.",
        }

    # Assessment and risk analysis are permitted unless the issuer is entirely unknown.
    set_perm(
        "portfolio_risk_analysis",
        BLOCKED if unassessed else PERMITTED,
        "unresolved holdings are excluded from risk analytics only if genuinely unidentifiable." if unassessed else "assessed issuer contributes to portfolio risk.",
    )
    set_perm(
        "existing_position_assessment",
        BLOCKED if unassessed else (_worst(PERMITTED_WITH_CONDITIONS, REQUIRES_REVIEW) if assessed_but_partial or manual_review else PERMITTED),
        "partial/manual-review coverage limits a confident assessment.",
    )

    # Maintain: missing evidence or a manual review may keep a position; it never forces a sale.
    maintain_state = PERMITTED_WITH_CONDITIONS if (unassessed or assessed_but_partial or manual_review) else PERMITTED
    set_perm("maintain_existing_position", maintain_state, "manual review and missing evidence never mechanically cause liquidation.")

    # Increase / open / valuation-driven optimization require a purchase-eligible, valued issuer.
    purchase_blocked_reason = None
    if unassessed:
        purchase_blocked_reason = "insufficient evidence (issuer unassessed); missing evidence is not health."
    elif has_critical or purchase_eligibility == "blocked":
        purchase_blocked_reason = "critical or serious red-flag/governance finding blocks automatic purchase pending analyst review."
    elif purchase_eligibility == "manual_review" or manual_review:
        purchase_blocked_reason = "manual review required before adding capital."
    elif assessed_but_partial or purchase_eligibility == "partial_coverage":
        purchase_blocked_reason = "partial research coverage; automatic purchase is not granted."
    elif eligibility.get("point_estimate_publishable") is not True:
        # WP1 invariant (Milestone 7.5): an authoritative valuation-derived company-specific
        # expected return requires affirmative publication evidence. Missing legacy publication
        # fields and withheld/diagnostic valuations both block valuation-driven allocation.
        reason = (
            "point estimate not publishable: withheld/diagnostic valuation cannot drive valuation-driven allocation."
            if eligibility.get("point_estimate_publishable") is False
            else "point estimate publication evidence is missing: legacy analysis is not affirmatively publishable."
        )
        purchase_blocked_reason = reason
    elif not valuation_available:
        purchase_blocked_reason = "no usable independent valuation."
    elif not expected_available:
        purchase_blocked_reason = "expected return is not defensible without a credible valuation."

    if purchase_blocked_reason:
        set_perm("increase_existing_position", REQUIRES_REVIEW if (manual_review and not unassessed and not has_critical) else BLOCKED, purchase_blocked_reason)
        set_perm("open_new_position", REQUIRES_REVIEW if (manual_review and not unassessed and not has_critical) else BLOCKED, purchase_blocked_reason)
        set_perm("valuation_driven_optimization", BLOCKED, purchase_blocked_reason)
    else:
        set_perm("increase_existing_position", PERMITTED, "purchase-eligible with usable valuation and defensible expected return.")
        set_perm("open_new_position", PERMITTED, "purchase-eligible with usable valuation and defensible expected return.")
        if eligibility.get("eligible_for_valuation_driven_allocation") is not True:
            set_perm(
                "valuation_driven_optimization",
                BLOCKED,
                "not eligible for valuation-driven allocation: allocation eligibility requires affirmative eligibility evidence (unresolved conditions, reliability flags or inadequate peer support).",
            )
        else:
            set_perm("valuation_driven_optimization", PERMITTED, "eligible for valuation-driven sizing.")

    # Reduce for risk management is always available when the holding is tradable; never blocked by a flag.
    set_perm("reduce_for_risk_management", PERMITTED, "risk-reduction sales are permitted regardless of a red flag; missing data is never used to force a sale.")
    set_perm(
        "mandatory_manual_review",
        REQUIRES_REVIEW if (manual_review or has_critical or unassessed) else PERMITTED,
        "analyst review required." if (manual_review or has_critical or unassessed) else "no mandatory review.",
    )
    set_perm("restricted_or_inaccessible", PERMITTED, "not restricted.")

    # Apply explicit dated analyst-review decisions (purchase-related upgrades only).
    applied = []
    for override in review_overrides or []:
        target_action = override.get("action")
        if target_action not in {"increase_existing_position", "open_new_position", "valuation_driven_optimization", "mandatory_manual_review"}:
            continue
        if override.get("expired") or override.get("rejected") or override.get("validation_errors"):
            continue
        if not override.get("expires_at") or not override.get("rationale"):
            continue  # an undated or unexplained decision cannot clear a block
        if not override.get("evidence_ids"):
            continue  # no evidence-linked decision may clear a finding
        if not override.get("analyst") or str(override.get("origin")) == "ai":
            continue  # a model cannot clear its own finding
        current = perms.get(target_action) or {}
        upgraded_state = PERMITTED_WITH_CONDITIONS
        if _RANK.get(upgraded_state, 0) < _RANK.get(current.get("permission", PERMITTED), 0) or current.get("permission") in {BLOCKED, REQUIRES_REVIEW}:
            perms[target_action] = {
                "permission": upgraded_state,
                "reason": f"analyst-review decision {override.get('decision_id')} ({override.get('analyst')}) applied; expiring {override.get('expires_at')}.",
                "override": override.get("decision_id"),
                "blocker_explanations": list(current.get("blocker_explanations") or []),
                "minimum_additional_evidence": list(current.get("minimum_additional_evidence") or []),
            }
            applied.append({"action": target_action, "decision_id": override.get("decision_id")})
    _minimum_all: list = []
    for _blocker in structured_blockers:
        for _item in _blocker.get("minimum_additional_evidence") or []:
            if _item not in _minimum_all:
                _minimum_all.append(_item)
    return {
        "actions": perms,
        "restricted": False,
        "blocker_explanations": structured_blockers,
        "minimum_additional_evidence": _minimum_all,
        "review_overrides_applied": applied,
        "note": "Action-specific permissions. A model cannot clear its own critical finding; missing evidence is never health; manual review never forces liquidation.",
    }


def decision_approved_actions(decision: dict, *, as_of: str | None = None) -> dict:
    """Evaluate a dated analyst-review decision for currency/expiry."""
    result = dict(decision)
    expires = str(decision.get("expires_at") or "")
    as_of = str(as_of or "")
    result["expired"] = bool(expires and as_of and expires[:10] < as_of[:10])
    result["origin"] = decision.get("origin") or "analyst"
    return result


__all__ = [
    "ACTIONS",
    "BLOCKED",
    "PERMITTED",
    "PERMITTED_WITH_CONDITIONS",
    "REQUIRES_REVIEW",
    "action_permissions",
    "calibrate_findings",
    "decision_approved_actions",
]
