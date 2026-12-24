# pylint: disable=cell-var-from-loop,consider-using-enumerate,expression-not-assigned,import-outside-toplevel,line-too-long,missing-function-docstring,redefined-outer-name,too-many-arguments,too-many-branches,too-many-locals,too-many-return-statements,too-many-statements,unused-argument,use-maxsplit-arg
"""Milestone 7.3D-14 — controlled AI adversarial review of material recommendations.

Reuses the existing :class:`invest.company.ai.OpenAIClient` (budget, cache, replay).  The AI is
asked to challenge material recommendations and surface unresolved questions, contradictions,
thesis-invalidation and missing evidence that could change a decision.  It receives **only public
company facts and the qualitative recommendation**: no private portfolio quantities, balances,
account identifiers or tax lots are ever transmitted.  The AI cannot authorise an action, cannot
override a hard constraint and cannot change any numerical sizing — its output is advisory and is
attached to the private report only.
"""

from __future__ import annotations

MATERIAL_CLASSIFICATIONS = {"increase", "reduce", "exit"}

SYSTEM = (
    "You are an adversarial investment reviewer. You receive only public company facts and a proposed "
    "qualitative action (increase/maintain/reduce/exit). You never see portfolio quantities, balances, "
    "account identifiers or tax lots, and you must not ask for them. Challenge the recommendation: "
    "give the strongest counter-argument, the missing evidence that could change the decision, any "
    "contradiction between valuation and market expectations, structural versus cyclical deterioration, "
    "management-credibility concerns, and the most plausible way the action could be wrong. Be specific "
    "and grounded in the supplied facts; do not invent numbers. Reply with JSON: "
    '{"counter_argument": str, "could_be_wrong_if": [str], "missing_evidence": [str], "confidence": "low|medium|high"}.'
)


def _public_facts(assessment: dict, action: str) -> dict:
    components = assessment.get("components") or {}
    valuation = components.get("intrinsic_valuation") or {}
    expected = components.get("reverse_dcf") or {}
    return {
        "ticker": assessment.get("ticker"),
        "issuer_name": assessment.get("issuer_name"),
        "proposed_action": action,
        "valuation_available": valuation.get("state") == "available",
        "base_value_per_share": valuation.get("base_value_per_share"),
        "valuation_currency": assessment.get("valuation_currency"),
        "market_implied_expectations": (expected.get("market_implied") or {}).get("expectations"),
        "competitive_deterioration": (components.get("competitive_position") or {}).get("deterioration_signals"),
        "red_flag_severity": (components.get("red_flags") or {}).get("highest_severity"),
        "thesis": (components.get("thesis") or {}).get("thesis_status"),
    }


def _sanitise(text) -> str:
    if isinstance(text, str):
        lowered = text.lower()
        for marker in ("account", "balance", "quantity held", "tax lot", "lot_id"):
            if marker in lowered:
                # Do not guess; simply drop any echo of private-data requests.
                return text.replace(marker, "[redacted]")
    return text


def adversarial_review(
    assessments: list[dict],
    decisions: list[dict],
    *,
    ai_client=None,
    budget_eur: float = 0.0,
    max_items: int = 8,
) -> dict:
    """Run an adversarial review over the most material decisions.

    Returns ``{status, reviews, skipped, budget}``.  Without a client the reviews are recorded as
    skipped (advisory only) — the deterministic recommendation stands regardless.
    """
    if ai_client is None or budget_eur <= 0:
        return {"status": "unavailable", "reviews": {}, "skipped": [d.get("issuer_id") for d in decisions], "reason": "no AI client / zero budget; AI review is optional and advisory."}
    by_issuer = {str(a.get("issuer_id")): a for a in assessments if a.get("issuer_id")}
    material = [d for d in decisions if d.get("classification") in MATERIAL_CLASSIFICATIONS]
    material.sort(key=lambda d: abs(d.get("capital_change_base") or 0.0), reverse=True)
    reviews = {}
    skipped = []
    spent_before = getattr(ai_client, "spent_eur", 0.0)
    for decision in material[:max_items]:
        issuer_id = str(decision.get("issuer_id"))
        assessment = by_issuer.get(issuer_id)
        if assessment is None:
            skipped.append(issuer_id)
            continue
        facts = _public_facts(assessment, decision.get("classification"))
        try:
            response = ai_client.chat_json("adversarial_review", SYSTEM, _compose_user(facts), max_output_tokens=500)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            reviews[issuer_id] = {"status": "error", "error": type(exc).__name__}
            continue
        reviews[issuer_id] = {
            "status": "reviewed",
            "counter_argument": _sanitise(response.get("counter_argument")),
            "could_be_wrong_if": [_sanitise(x) for x in response.get("could_be_wrong_if", []) if isinstance(x, str)],
            "missing_evidence": [_sanitise(x) for x in response.get("missing_evidence", []) if isinstance(x, str)],
            "confidence": response.get("confidence"),
            "advisory_only": True,
            "privacy": "public company facts only; no portfolio data transmitted",
        }
    spent = getattr(ai_client, "spent_eur", 0.0) - spent_before
    return {
        "status": "completed" if reviews else "skipped",
        "reviews": reviews,
        "skipped": skipped,
        "material_reviewed": len(reviews),
        "spend_eur": round(spent, 6),
        "note": "AI review is advisory; it cannot authorise actions, change sizing or override constraints.",
    }


def _compose_user(facts: dict) -> str:
    import json  # pylint: disable=import-outside-toplevel

    return "Public company facts and proposed action (JSON):\n" + json.dumps(facts, default=str, sort_keys=True)


__all__ = ["MATERIAL_CLASSIFICATIONS", "adversarial_review"]
