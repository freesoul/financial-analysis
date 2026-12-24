# pylint: disable=cell-var-from-loop,consider-using-enumerate,expression-not-assigned,import-outside-toplevel,line-too-long,missing-function-docstring,redefined-outer-name,too-many-arguments,too-many-branches,too-many-locals,too-many-return-statements,too-many-statements,unused-argument,use-maxsplit-arg
"""Milestone 7.3A-4 — automatic research-completion plan and decisionability map.

Before optimisation, determine (a) what information is missing for each material holding and
(b) which decisions genuinely cannot be made yet and why.  The plan prioritises additional research
by economic value of information rather than by request order:

    priority ∝ position_weight
               x (risk_contribution multiplier)
               x (uncertainty multiplier)
               x (potential allocation change multiplier)
               x (red-flag severity multiplier)
               / (cache availability discount)

Unresolved holdings remain in portfolio risk (they are not silently excluded); the output lists
exactly which decision types are blocked and the reason, so the decision report can separate
executable actions from decisions blocked by insufficient evidence.
"""

from __future__ import annotations

from .security_assessment import PARTIAL, UNAVAILABLE

# Weights used to prioritise research effort (deterministic; no arbitrary randomness).
WEIGHT_POSITION = 1.0
WEIGHT_RISK = 0.5
WEIGHT_UNCERTAINTY = 0.5
WEIGHT_ALLOCATION = 0.3
WEIGHT_REDFLAG = 0.5
CACHE_DISCOUNT = 0.25

SEVERITY_MULTIPLIER = {"critical": 2.0, "high": 1.75, "medium": 1.4, "low": 1.1, "none": 1.0, None: 1.0}
UNCERTAINTY_MULTIPLIER = {"high": 0.7, "medium": 0.85, "low": 1.0, None: 0.7}


def _num(value):
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


DECISION_BLOCKERS = {
    "valuation_driven_optimization": "requires a usable independent valuation and purchase-eligible issuer",
    "increase_existing_position": "requires purchase eligibility (valuation + deflated red-flag review)",
    "open_new_position": "requires purchase eligibility (valuation + deflated red-flag review)",
    "reduce_for_risk_management": "only blocked for restricted/inaccessible holdings",
    "maintain_existing_position": "never blocked by missing research",
}


def _decision_blockers(assessment: dict, permissions: dict | None) -> list[dict]:
    blocked = []
    perms = (permissions or {}).get("actions") or {}
    for action, reason in DECISION_BLOCKERS.items():
        perm = (perms.get(action) or {}).get("permission")
        if perm in {"blocked", "requires_manual_review"}:
            blocked.append({"action": action, "permission": perm, "reason": (perms.get(action) or {}).get("reason") or reason})
    return blocked


def research_plan(
    assessments: list[dict],
    *,
    positions_by_issuer: dict[str, list[dict]] | None = None,
    risk_contributions: dict[str, float] | None = None,
    portfolio_nav: float | None = None,
    permissions_by_issuer: dict[str, dict] | None = None,
    cached_tickers: set[str] | None = None,
    material_weight_threshold: float = 0.01,
) -> dict:
    """Prioritised research-completion plan and per-issuer decision blockers."""
    positions_by_issuer = positions_by_issuer or {}
    risk_contributions = risk_contributions or {}
    cached_tickers = cached_tickers or set()
    nav = _num(portfolio_nav) or 0.0
    rows = []
    unresolved = []
    for assessment in assessments:
        issuer_id = assessment.get("issuer_id")
        components = assessment.get("components") or {}
        coverage = assessment.get("coverage") or {}
        listings = assessment.get("listings") or positions_by_issuer.get(issuer_id) or []
        value = sum(float(row.get("market_value_base") or 0.0) for row in listings)
        weight = (value / nav) if nav > 0 else None
        missing_components = [name for name, comp in components.items() if comp.get("state") == UNAVAILABLE]
        partial_components = [name for name, comp in components.items() if comp.get("state") == PARTIAL]
        expected = assessment.get("expected_return_bounded") or {}
        if not expected.get("available"):
            missing_components.append("expected_returns")
        highest_severity = (components.get("red_flags") or {}).get("highest_severity")
        uncertainty = "high" if not expected.get("available") else (expected.get("confidence") or "medium")
        risk_contrib = abs(float(risk_contributions.get(str(issuer_id)) or 0.0))
        potential_change = 1.0 + (risk_contrib * 10.0) + (0.5 if not expected.get("available") else 0.0)
        ticker = str(assessment.get("analysis_ticker") or assessment.get("ticker") or issuer_id or "").upper()
        cached = ticker in cached_tickers
        weight_term = max(weight or 0.0, 1e-4)
        score = (
            weight_term
            * (1.0 + WEIGHT_RISK * min(risk_contrib * 5.0, 3.0))
            * (1.0 + WEIGHT_UNCERTAINTY * (1.0 - min(UNCERTAINTY_MULTIPLIER.get(uncertainty, 0.7), 1.0)))
            * (1.0 + WEIGHT_ALLOCATION * (potential_change - 1.0))
            * (1.0 + WEIGHT_REDFLAG * (SEVERITY_MULTIPLIER.get(highest_severity, 1.0) - 1.0))
            * (1.0 - CACHE_DISCOUNT if cached else 1.0)
        )
        blockers = _decision_blockers(assessment, (permissions_by_issuer or {}).get(str(issuer_id)))
        row = {
            "issuer_id": issuer_id,
            "ticker": assessment.get("ticker"),
            "analysis_ticker": assessment.get("analysis_ticker"),
            "weight": weight,
            "value_base": round(value, 2),
            "coverage_ratio": coverage.get("ratio"),
            "missing_components": missing_components,
            "partial_components": partial_components,
            "highest_severity": highest_severity,
            "uncertainty": uncertainty,
            "risk_contribution": round(risk_contrib, 6),
            "cached_research_available": cached,
            "priority_score": round(score, 8),
            "blocked_decisions": blockers,
            "value_of_information_note": "Higher score = more valuable incremental research; cache availability discounts the score.",
        }
        rows.append(row)
        if assessment.get("status") == "insufficient_evidence" or coverage.get("ratio") is None:
            unresolved.append(
                {
                    "issuer_id": issuer_id,
                    "ticker": assessment.get("ticker"),
                    "reason": assessment.get("reason") or (components.get("intrinsic_valuation") or {}).get("reason"),
                    "value_base": round(value, 2),
                    "weight": weight,
                    "included_in_portfolio_risk": True,
                }
            )
    rows.sort(key=lambda row: row["priority_score"], reverse=True)
    material = [row for row in rows if (row.get("weight") or 0.0) >= material_weight_threshold]
    blocked_decision_count = sum(len(row["blocked_decisions"]) for row in rows)
    return {
        "research_priority": rows,
        "material_holdings": len(material),
        "unresolved_holdings": unresolved,
        "unresolved_weight": round(sum((row.get("weight") or 0.0) for row in unresolved), 6),
        "blocked_decision_count": blocked_decision_count,
        "partial_analysis_supported": True,
        "note": "Unresolved holdings remain in portfolio risk; decisions that cannot be made are listed with reasons rather than fabricated.",
    }


def extract_missing_inputs(analysis: dict | None) -> dict:
    """Summarise what evidence an analysis still lacks (for research depth planning)."""
    analysis = analysis or {}
    valuation = analysis.get("valuation") or {}
    eligibility = analysis.get("eligibility") or {}
    return {
        "valuation_available": bool(eligibility.get("valuation_available")),
        "missing_information": valuation.get("missing_information") or [],
        "data_gaps": valuation.get("data_gaps") or [],
        "unresolved_claims": valuation.get("unresolved_claims") or [],
        "flags": eligibility.get("flags") or [],
        "manual_review_required": eligibility.get("manual_review_required"),
    }


__all__ = [
    "DECISION_BLOCKERS",
    "extract_missing_inputs",
    "research_plan",
]
