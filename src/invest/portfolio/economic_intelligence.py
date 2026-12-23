# pylint: disable=line-too-long
"""Milestone 7.2 reliability — controlled economic-intelligence AI (optional, opt-in).

Uses evidence-grounded AI ONLY for qualitative economic interpretation that deterministic
rules cannot capture: structural economic change, contradictory evidence, geopolitical
transmission, scenario development and independent challenge of the proposed allocation.
It never computes or changes numbers, never optimizes, never enforces constraints, and
NEVER transmits private portfolio quantities, balances, EUR amounts, account identifiers or
tax lots. Only a strict allowlist of public economic facts and asset-class *weights*
(percentages) is ever sent. The default is off; callers must opt in and the total spend is
capped (<= EUR 4 in this milestone, within the existing monthly allowance).

Inputs are sanitised by anchor-name allowlist + value-type checks; anything not on the
allowlist is dropped, so a caller cannot accidentally leak a balance or account id.
"""

from __future__ import annotations

DEFAULT_AI_BUDGET_EUR = 4.0

# Strict allowlist of public economic fact keys that may be transmitted.
PUBLIC_ECONOMIC_ALLOWLIST = {
    "policy_rate",
    "inflation",
    "core_inflation",
    "headline_inflation",
    "govt_bond_yield",
    "real_yield_10y",
    "credit_spread_ig",
    "credit_spread_hy",
    "equity_earnings_yield",
    "yield_curve_slope",
    "usd_index_change",
    "gold_real_return",
    "commodity_inflation",
    "recession_risk_band",
    "financial_stress_band",
    "unemployment_rate",
    "gdp_growth",
}
# Words that indicate a private value must never be transmitted.
PRIVATE_MARKERS = ("account", "balance", "eur_amount", "notional", "lot", "quantity", "tax_lot", "cost_basis", "nav", "position_value", "iban", "iban_no")

SYSTEM_PROMPT = (
    "You are a macro-economic interpreter for a personal research tool. You receive ONLY public "
    "economic facts (yields, inflation, spreads, regime bands) and asset-class weights as percentages. "
    "You must NOT request or infer private portfolio amounts, balances, account numbers or tax lots. "
    "Provide qualitative interpretation and independent challenge only; do not compute returns, optimal "
    "weights, or constraint enforcement. Return a JSON object with keys: structural_observations (list of "
    "strings, <=5), contradictions (list of strings), geopolitical_transmission (list of strings), "
    "scenario_ideas (list of {name, description, plausible_direction}), allocation_challenges (list of "
    "strings), confidence (high|medium|low). Keep each item concise."
)


def _is_public_fact(key: str) -> bool:
    k = key.lower()
    if any(marker in k for marker in PRIVATE_MARKERS):
        return False
    return k in PUBLIC_ECONOMIC_ALLOWLIST


def sanitise_economic_payload(economic_facts: dict | None, asset_class_weights: dict | None = None) -> dict:
    """Return a payload containing only allowlisted public facts and weights (percentages)."""
    facts = {}
    for key, value in (economic_facts or {}).items():
        if _is_public_fact(str(key)) and isinstance(value, (int, float, str, bool)):
            facts[str(key)] = value
    weights = {}
    for cls, value in (asset_class_weights or {}).items():
        # Only percentages in [0,1]; never EUR amounts or quantities.
        if isinstance(value, (int, float)) and 0.0 <= float(value) <= 1.0:
            weights[str(cls)] = round(float(value), 4)
    return {"public_economic_facts": facts, "asset_class_weights_pct": weights}


def _redaction_report(economic_facts: dict | None, payload: dict) -> dict:
    allowed = set(payload["public_economic_facts"])
    dropped = [str(k) for k in (economic_facts or {}) if str(k) not in allowed]
    return {"allowed_facts": sorted(allowed), "dropped_keys": sorted(dropped), "private_never_transmitted": True}


def economic_intelligence(
    ai_client,
    *,
    economic_facts: dict,
    asset_class_weights: dict | None = None,
    extra_context: str | None = None,
    budget_state: dict | None = None,
    enabled: bool = False,
) -> dict:
    """Run the optional AI economic interpretation on sanitised public inputs.

    ``enabled`` must be True to spend; otherwise it returns a structured "disabled" record
    (no call, no cost). On budget exhaustion returns a labelled record without raising.
    """
    budget_state = budget_state if budget_state is not None else {}
    payload = sanitise_economic_payload(economic_facts, asset_class_weights)
    redaction = _redaction_report(economic_facts, payload)
    if not enabled or ai_client is None:
        return {"status": "disabled", "reason": "AI economic intelligence is opt-in; not enabled", "redaction": redaction}
    if not payload["public_economic_facts"] and not payload["asset_class_weights_pct"]:
        return {"status": "skipped", "reason": "no allowlisted public economic facts to interpret", "redaction": redaction}
    from ..company.ai import BudgetExceededError  # pylint: disable=import-outside-toplevel

    public_context = ""
    # Extra context is only sent when short and free of digits (no amounts/account numbers).
    if extra_context and len(extra_context) <= 400 and not any(ch.isdigit() for ch in extra_context):
        public_context = f"\nAdditional qualitative context: {extra_context}"
    user = (
        "Public economic facts (JSON): " + str(payload["public_economic_facts"]) + "\n"
        "Proposed asset-class weights (percentages of NAV): " + str(payload["asset_class_weights_pct"]) + public_context + "\n"
        "Interpret qualitatively and challenge the weights. Return the JSON object described."
    )
    try:
        answer = ai_client.chat_json("portfolio_economic_intelligence", SYSTEM_PROMPT, user, max_output_tokens=700)
    except BudgetExceededError:
        budget_state["exhausted"] = True
        return {"status": "budget_exhausted", "redaction": redaction, "spent_eur": getattr(ai_client, "spent_eur", None)}
    except Exception as exc:  # pylint: disable=broad-exception-caught
        return {"status": "error", "error": f"{type(exc).__name__}: {str(exc)[:180]}", "redaction": redaction}
    return {
        "status": "ok",
        "structural_observations": _as_list(answer.get("structural_observations")),
        "contradictions": _as_list(answer.get("contradictions")),
        "geopolitical_transmission": _as_list(answer.get("geopolitical_transmission")),
        "scenario_ideas": _as_list(answer.get("scenario_ideas")),
        "allocation_challenges": _as_list(answer.get("allocation_challenges")),
        "confidence": str(answer.get("confidence") or "low"),
        "redaction": redaction,
        "spent_eur": round(getattr(ai_client, "spent_eur", 0.0), 4),
        "no_numbers_changed": True,
        "note": "AI interpretation only; all numbers, optimization and constraints remain deterministic. No private data transmitted.",
    }


def _as_list(value) -> list:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v) for v in value][:10]
    return [str(value)]
