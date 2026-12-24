"""Milestone 7.2E-I — valuation and portfolio integration of red-flag findings.

Turns findings into *consequences* without double-counting an economic risk and without
arbitrary numerical valuation penalties. Related findings are aggregated by underlying economic
cause, so the same risk expressed in three rules yields one consequence. Critical unresolved
evidence-backed findings block automatic purchase eligibility (never an automatic sell). An
issuer with no coverage is ``unassessed`` — never treated as healthy.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, too-many-boolean-expressions, invalid-name, redefined-outer-name, chained-comparison, unused-argument, line-too-long

from __future__ import annotations

from .models import (
    ACTIONABLE_STATUSES,
    MATERIALITY_RANK,
    SEVERITY_RANK,
    EligibilityEffect,
    Finding,
    Severity,
    Status,
)

# Economic causes group rules that express the same underlying risk.
CAUSE_BY_CATEGORY = {
    "accounting_and_financial_quality": "reported_earnings_reliability",
    "management_and_governance": "management_and_governance",
    "capital_allocation": "capital_discipline",
    "guidance_and_promises": "management_credibility",
    "business_and_competitive": "business_durability",
    "investment_thesis": "thesis_integrity",
}


def economic_cause(finding: Finding) -> str:
    return CAUSE_BY_CATEGORY.get(finding.category, finding.category or "other")


def aggregate_by_cause(findings: list) -> dict:
    """Group findings by underlying economic cause, keeping the worst representative per cause."""
    groups: dict[str, list] = {}
    for f in findings:
        groups.setdefault(economic_cause(f), []).append(f)
    aggregated = {}
    for cause, items in groups.items():
        actionable = [f for f in items if _status(f) in ACTIONABLE_STATUSES]
        pool = actionable or items
        worst = max(pool, key=lambda f: (SEVERITY_RANK[_severity(f)], MATERIALITY_RANK.get(_materiality(f), 0)))
        aggregated[cause] = {
            "cause": cause,
            "finding_count": len(items),
            "actionable_count": len(actionable),
            "max_severity": _severity(worst).value,
            "max_materiality": _materiality(worst).value,
            "representative_rule": worst.rule_id,
            "representative_statement": worst.statement,
            "rules": sorted({f.rule_id for f in items}),
        }
    return aggregated


def _status(f):
    return f.status if isinstance(f, Status) else Status(f.status)


def _severity(f):
    return f.severity if isinstance(f, Severity) else Severity(f.severity)


def _materiality(f):
    from .models import Materiality

    m = f.materiality
    return m if isinstance(m, Materiality) else Materiality(m)


def consequence_model(findings: list) -> dict:
    """Compute the valuation/eligibility consequence from aggregated causes (no double count)."""
    aggregated = aggregate_by_cause(findings)
    reduced_confidence_causes = [c for c, g in aggregated.items() if g["actionable_count"] > 0]
    manual_review_causes = [c for c, g in aggregated.items() if g["actionable_count"] > 0 and SEVERITY_RANK[Severity(g["max_severity"])] >= SEVERITY_RANK[Severity.HIGH]]
    critical = [c for c, g in aggregated.items() if g["max_severity"] == Severity.CRITICAL.value and g["actionable_count"] > 0]
    block_purchase = bool(critical)
    return {
        "by_cause": aggregated,
        "reduced_confidence_causes": reduced_confidence_causes,
        "manual_review_causes": manual_review_causes,
        "critical_causes": critical,
        "purchase_eligibility": {
            "automatic_purchase_allowed": not block_purchase,
            "requires_manual_review": bool(manual_review_causes) or block_purchase,
            "blocking_causes": critical,
            "note": "A critical unresolved evidence-backed finding blocks automatic purchase eligibility pending review; it never triggers an automatic sell of an existing holding.",
        },
        "confidence_penalty": EligibilityEffect.REDUCED_CONFIDENCE.value if reduced_confidence_causes else EligibilityEffect.NONE.value,
        # No numeric valuation haircut: consequences are confidence/review/scenario based, not arbitrary %.
        "valuation_haircut": None,
        "double_counting_avoided": True,
        "note": (
            "Consequences are grouped by economic cause so one risk is not counted across cash-flow, "
            "discount-rate and confidence channels simultaneously. No arbitrary numerical valuation penalty "
            "is applied; the effect is additional evidence requirements, reduced confidence, wider uncertainty, "
            "downside scenarios, manual review and purchase-eligibility restrictions."
        ),
    }


def issuer_assessment(findings: list, *, covered: bool = True, coverage: dict | None = None) -> dict:
    """Per-issuer summary: highest severity, eligibility, unassessed exposure flag.

    ``covered`` is retained for backwards compatibility but is no longer trusted on its own:
    when a ``coverage`` block (from :func:`redflags.coverage.assess_coverage`) is supplied the
    eligibility is derived from evidence. A nonempty list of ``unknown`` findings is **not**
    coverage — such an issuer is ``unassessed``/``insufficient_evidence``, never healthy.
    """
    actionable = [f for f in findings if _status(f) in ACTIONABLE_STATUSES]
    actionable.sort(key=lambda f: SEVERITY_RANK[_severity(f)], reverse=True)
    if coverage is not None:
        return _assessment_from_coverage(findings, actionable, coverage)
    if not covered or (not findings):
        return {
            "covered": False,
            "unassessed": True,
            "highest_severity": None,
            "actionable_count": 0,
            "purchase_eligibility": "unassessed",
            "note": "No coverage: the issuer is unassessed, NOT healthy.",
        }
    # Even without an explicit coverage block, unknown-only findings must never look covered.
    if not actionable and all(_status(f) in (Status.UNKNOWN, Status.NOT_APPLICABLE) for f in findings):
        return {
            "covered": False,
            "unassessed": True,
            "highest_severity": None,
            "actionable_count": 0,
            "purchase_eligibility": "unassessed",
            "note": "Only missing-evidence/not-applicable findings: the issuer is unassessed, NOT healthy.",
        }
    consequence = consequence_model(findings)
    return {
        "covered": True,
        "unassessed": False,
        "highest_severity": actionable[0].severity.value if actionable else "none",
        "actionable_count": len(actionable),
        "purchase_eligibility": "blocked"
        if not consequence["purchase_eligibility"]["automatic_purchase_allowed"]
        else ("manual_review" if consequence["purchase_eligibility"]["requires_manual_review"] else "allowed"),
        "consequence": consequence,
    }


def _assessment_from_coverage(findings: list, actionable: list, coverage: dict) -> dict:
    """Combine the finding consequence model with the evidence-coverage gate."""
    consequence = consequence_model(findings)
    cov_elig = (coverage or {}).get("eligibility") or {}
    purchase = cov_elig.get("purchase_eligibility", "unassessed")
    overall = cov_elig.get("overall_assessment", (coverage or {}).get("overall", "unassessed"))
    cat_fraction = cov_elig.get("category_assessed_fraction")
    if cat_fraction is None:
        cat_fraction = (coverage or {}).get("category_assessed_fraction", 0.0)
    pe = consequence["purchase_eligibility"]

    # A critical finding always blocks automatic purchase eligibility pending review.
    if not pe["automatic_purchase_allowed"]:
        purchase = "blocked"
    elif pe["requires_manual_review"] and purchase in ("assessed", "partial_coverage", "allowed", "limitation"):
        purchase = "manual_review"
    elif overall in ("unassessed", "not_applicable") and not actionable:
        purchase = "unassessed"
    elif purchase == "assessed":
        # Coverage gate on *categories*: a category with no usable evidence restricts; merely
        # unsupported optional diagnostics are recorded as explicit limitations.
        if cat_fraction >= 0.999:
            purchase = "allowed"
        elif cat_fraction >= 0.5:
            purchase = "limitation"
        else:
            purchase = "partial_coverage"

    unassessed = overall in ("unassessed", "not_applicable") and not actionable
    return {
        "covered": not unassessed,
        "unassessed": unassessed,
        "highest_severity": actionable[0].severity.value if actionable else "none",
        "actionable_count": len(actionable),
        "purchase_eligibility": purchase,
        "coverage_overall": overall,
        "assessed_fraction": (coverage or {}).get("assessed_fraction"),
        "category_assessed_fraction": cat_fraction,
        "coverage_reason": cov_elig.get("reason"),
        "consequence": consequence,
        "note": _assessment_note(purchase, actionable, overall),
    }


def _restriction_categories(coverage: dict) -> list[str]:
    rows = (coverage or {}).get("categories") or {}
    return sorted(cat for cat, row in rows.items() if row.get("state") == "unassessed" and row.get("applicable_rules"))


def _assessment_note(purchase: str, actionable: list, overall: str) -> str:
    if purchase == "unassessed":
        return "No usable evidence retrieved: the issuer is unassessed, NOT healthy."
    if purchase == "insufficient_evidence":
        return "Evidence retrieved is insufficient to reach a conclusion about the issuer."
    if purchase == "partial_coverage":
        return "Some concerns may exist, but research coverage is partial; automatic purchase eligibility is not granted."
    if purchase == "limitation":
        return "Adequate investigation with no identified concern; shorter histories or unsupported diagnostics are recorded as explicit limitations."
    if purchase == "manual_review":
        return "Serious findings or incomplete coverage require manual review before purchase eligibility."
    if purchase == "blocked":
        return "A critical unresolved finding blocks automatic purchase eligibility pending review (never an automatic sell)."
    if actionable:
        return "Automatic purchase eligibility is restricted by coverage/severity; see consequences."
    return "Adequate investigation with no identified concern."


def portfolio_red_flag_summary(holdings: list[dict], nav_by_issuer: dict | None = None) -> dict:
    """Aggregate per-holding findings into a portfolio view without double-counting NAV.

    ``holdings`` items: {issuer_id, nav (optional), findings (list), covered (bool),
    coverage (optional dict), thesis (optional dict), research_eligible (bool, default True)}.
    Total NAV affected counts an issuer at most once (across all its causes), at its highest
    severity. Research-eligible NAV is reported separately from total portfolio NAV so that
    non-equity sleeves are never counted as covered company research.
    """
    nav_by_issuer = nav_by_issuer or {}
    highest = []
    newly_emerging = []
    worsening = []
    resolved = []
    invalidated_theses = []
    manual_review = []
    unassessed = []
    management_credibility = []
    overlapping_causes: dict[str, list] = {}
    affected_nav = 0.0
    total_nav = 0.0
    covered_nav = 0.0
    research_eligible_nav = 0.0
    affected_research_eligible_nav = 0.0
    category_coverage: dict[str, dict] = {}
    for h in holdings:
        issuer = h["issuer_id"]
        nav = float(h.get("nav") if h.get("nav") is not None else nav_by_issuer.get(issuer, 0.0) or 0.0)
        total_nav += nav
        research_eligible = bool(h.get("research_eligible", True))
        if research_eligible:
            research_eligible_nav += nav
        covered = h.get("covered", True)
        findings = h.get("findings") or []
        coverage = h.get("coverage")
        if coverage is not None:
            for cat, row in (coverage.get("categories") or {}).items():
                bucket = category_coverage.setdefault(cat, {"label": row.get("label"), "issuers": 0, "assessed_issuers": 0, "nav": 0.0, "assessed_nav": 0.0})
                if research_eligible:
                    bucket["nav"] += nav
                    if row.get("state") in ("fully_assessed", "partially_assessed"):
                        bucket["assessed_issuers"] += 1
                        bucket["assessed_nav"] += nav
        assessment = issuer_assessment(findings, covered=covered, coverage=coverage)
        if assessment["unassessed"]:
            unassessed.append({"issuer_id": issuer, "nav": nav, "state": (coverage or {}).get("overall", "unassessed")})
            continue
        if coverage is not None and coverage.get("overall") in ("fully_assessed", "partially_assessed"):
            covered_nav += nav
        if assessment["actionable_count"] > 0:
            affected_nav += nav  # counted once per issuer regardless of number of causes
            if research_eligible:
                affected_research_eligible_nav += nav
            causes = (assessment.get("consequence") or {}).get("by_cause") or {}
            highest.append(
                {
                    "issuer_id": issuer,
                    "nav": nav,
                    "highest_severity": assessment["highest_severity"],
                    "actionable_count": assessment["actionable_count"],
                    "causes": sorted(c for c, g in causes.items() if g.get("actionable_count", 0) > 0),
                }
            )
            actionable_causes = [c for c, g in causes.items() if g.get("actionable_count", 0) > 0]
            if len(actionable_causes) > 1:
                for cause in actionable_causes:
                    overlapping_causes.setdefault(cause, []).append(issuer)
        for f in findings:
            state = f.lifecycle.value if hasattr(f.lifecycle, "value") else str(f.lifecycle)
            if state == "new" and _status(f) in ACTIONABLE_STATUSES:
                newly_emerging.append({"issuer_id": issuer, "rule_id": f.rule_id, "severity": _severity(f).value})
            elif state == "worsening":
                worsening.append({"issuer_id": issuer, "rule_id": f.rule_id, "severity": _severity(f).value})
            elif state == "resolved":
                resolved.append({"issuer_id": issuer, "rule_id": f.rule_id})
            if getattr(f, "category", "") == "investment_thesis" and state in ("partially_invalidated", "invalidated"):
                invalidated_theses.append({"issuer_id": issuer, "rule_id": f.rule_id, "state": state})
            if (
                _status(f) in ACTIONABLE_STATUSES
                and _severity(f) in (Severity.HIGH, Severity.CRITICAL)
                and getattr(f, "category", "") in ("guidance_and_promises", "management_and_governance")
                and f.rule_id.startswith(("GUIDE_", "GOV_"))
            ):
                management_credibility.append({"issuer_id": issuer, "rule_id": f.rule_id, "severity": _severity(f).value})
        if assessment["purchase_eligibility"] in ("blocked", "manual_review", "partial_coverage"):
            manual_review.append({"issuer_id": issuer, "nav": nav, "eligibility": assessment["purchase_eligibility"]})
    highest.sort(key=lambda x: SEVERITY_RANK[Severity(x["highest_severity"])], reverse=True)
    overlapping = {cause: sorted(set(issuers)) for cause, issuers in overlapping_causes.items() if len(set(issuers)) > 1}
    for row in category_coverage.values():
        row["assessed_nav_fraction"] = round(row["assessed_nav"] / row["nav"], 4) if row["nav"] else None
    return {
        "highest_severity_findings": highest,
        "newly_emerging": newly_emerging,
        "worsening": worsening,
        "resolved": resolved,
        "invalidated_theses": invalidated_theses,
        "manual_review": manual_review,
        "management_credibility": management_credibility,
        "overlapping_causes": overlapping,
        "unassessed": unassessed,
        "category_coverage": dict(sorted(category_coverage.items())),
        "total_nav": round(total_nav, 2),
        "affected_nav": round(affected_nav, 2),
        "covered_nav": round(covered_nav, 2),
        "research_eligible_nav": round(research_eligible_nav, 2),
        "non_research_eligible_nav": round(total_nav - research_eligible_nav, 2),
        "affected_research_eligible_nav": round(affected_research_eligible_nav, 2),
        "affected_nav_fraction": round(affected_nav / total_nav, 4) if total_nav else None,
        "research_coverage": round(covered_nav / research_eligible_nav, 4) if research_eligible_nav else None,
        "affected_research_eligible_fraction": round(affected_research_eligible_nav / research_eligible_nav, 4) if research_eligible_nav else None,
        "note": (
            "NAV affected counts each issuer once (highest severity); overlapping causes are not summed repeatedly. "
            "Research-eligible NAV excludes cash/funds/commodities/crypto and is reported separately from total portfolio NAV. "
            "Unassessed issuers are NOT counted as healthy, and an issuer with only unknown findings is unassessed."
        ),
    }
