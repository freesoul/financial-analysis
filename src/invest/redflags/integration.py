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


def issuer_assessment(findings: list, *, covered: bool = True) -> dict:
    """Per-issuer summary: highest severity, eligibility, unassessed exposure flag."""
    actionable = [f for f in findings if _status(f) in ACTIONABLE_STATUSES]
    actionable.sort(key=lambda f: SEVERITY_RANK[_severity(f)], reverse=True)
    if not covered or (not findings):
        return {
            "covered": False,
            "unassessed": True,
            "highest_severity": None,
            "actionable_count": 0,
            "purchase_eligibility": "unassessed",
            "note": "No coverage: the issuer is unassessed, NOT healthy.",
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


def portfolio_red_flag_summary(holdings: list[dict], nav_by_issuer: dict | None = None) -> dict:
    """Aggregate per-holding findings into a portfolio view without double-counting NAV.

    ``holdings`` items: {issuer_id, nav (optional), findings (list), covered (bool)}.
    Total NAV affected counts an issuer at most once (across all its causes), highest severity.
    """
    nav_by_issuer = nav_by_issuer or {}
    highest = []
    newly_emerging = []
    worsening = []
    resolved = []
    invalidated_theses = []
    manual_review = []
    unassessed = []
    affected_nav = 0.0
    total_nav = 0.0
    covered_nav = 0.0
    for h in holdings:
        issuer = h["issuer_id"]
        nav = float(h.get("nav") if h.get("nav") is not None else nav_by_issuer.get(issuer, 0.0) or 0.0)
        total_nav += nav
        covered = h.get("covered", True)
        findings = h.get("findings") or []
        if not covered or not findings:
            unassessed.append({"issuer_id": issuer, "nav": nav})
            continue
        covered_nav += nav
        assessment = issuer_assessment(findings, covered=True)
        if assessment["actionable_count"] > 0:
            affected_nav += nav  # counted once per issuer regardless of number of causes
            highest.append({"issuer_id": issuer, "nav": nav, "highest_severity": assessment["highest_severity"], "actionable_count": assessment["actionable_count"]})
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
        if assessment["purchase_eligibility"] in ("blocked", "manual_review"):
            manual_review.append({"issuer_id": issuer, "nav": nav, "eligibility": assessment["purchase_eligibility"]})
    highest.sort(key=lambda x: SEVERITY_RANK[Severity(x["highest_severity"])], reverse=True)
    return {
        "highest_severity_findings": highest,
        "newly_emerging": newly_emerging,
        "worsening": worsening,
        "resolved": resolved,
        "invalidated_theses": invalidated_theses,
        "manual_review": manual_review,
        "unassessed": unassessed,
        "total_nav": round(total_nav, 2),
        "affected_nav": round(affected_nav, 2),
        "covered_nav": round(covered_nav, 2),
        "affected_nav_fraction": round(affected_nav / total_nav, 4) if total_nav else None,
        "research_coverage": round(covered_nav / total_nav, 4) if total_nav else None,
        "note": "NAV affected counts each issuer once (highest severity) — overlapping causes are not summed repeatedly. Unassessed issuers are NOT counted as healthy.",
    }
