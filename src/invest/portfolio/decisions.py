# pylint: disable=cell-var-from-loop,consider-using-enumerate,expression-not-assigned,import-outside-toplevel,line-too-long,missing-function-docstring,redefined-outer-name,too-many-arguments,too-many-branches,too-many-locals,too-many-return-statements,too-many-statements,unused-argument,use-maxsplit-arg
"""Milestone 7.3D-12 — actionable decision engine.

Produces one classification per security — increase, maintain, reduce, exit, monitor, investigate,
restricted, insufficient evidence — from the 7.3A assessment, action permissions and 7.3C
implementable trades.  It distinguishes the desirability of owning a company from the desirability
of buying more at today's price, so a good business can be overpriced and an undervalued business
can be deteriorating.

Every recommendation carries the fields the specification requires.  All numbers are deterministic;
AI never authorises an action or overrides a hard constraint (the AI review is advisory only).
"""

from __future__ import annotations

INCREASE = "increase"
MAINTAIN = "maintain"
REDUCE = "reduce"
EXIT = "exit"
MONITOR = "monitor"
INVESTIGATE = "investigate"
RESTRICTED = "restricted"
INSUFFICIENT = "insufficient evidence"

CLASSIFICATIONS = (INCREASE, MAINTAIN, REDUCE, EXIT, MONITOR, INVESTIGATE, RESTRICTED, INSUFFICIENT)


def _num(value):
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _trade_for(trades: dict, asset_id: str) -> list[dict]:
    return [t for t in trades.get("trades") or [] if t.get("asset_id") == asset_id]


def _unfunded_for(trades: dict, asset_id: str) -> list[dict]:
    return [t for t in trades.get("unfunded_buys") or [] if t.get("asset_id") == asset_id]


def classify(
    assessment: dict, permissions: dict, trades: dict, *, asset_id: str | None, current_weight: float | None, proposed_weight: float | None, permission_key: str = "increase_existing_position"
) -> dict:
    """Return a deterministic classification for one security."""
    names = permissions.get("actions") or {}
    perm = (names.get(permission_key) or {}).get("permission")
    components = assessment.get("components") or {}
    expected = assessment.get("expected_return_bounded") or {}
    trades_for_asset = _trade_for(trades, asset_id) if asset_id else []
    unfunded = _unfunded_for(trades, asset_id) if asset_id else []
    delta = sum(t.get("value_base") or 0.0 for t in trades_for_asset)
    # restricted / insufficient evidence first: these never force a sale.
    if permissions.get("restricted"):
        return {"classification": RESTRICTED, "reason": "restricted or inaccessible holding; may be maintained but never traded or used as funding."}
    if (assessment.get("status") == "insufficient_evidence" or (components.get("intrinsic_valuation") or {}).get("state") == "unavailable") and not trades_for_asset:
        return {"classification": INSUFFICIENT, "reason": "no credible valuation; the holding is kept at its current weight rather than sold (missing evidence is not health)."}
    if delta > 1e-6 and not unfunded and perm in {"permitted", "permitted_with_conditions"}:
        return {"classification": INCREASE, "reason": "purchase recommended by the optimiser with a defensible expected benefit and a funded source."}
    if unfunded:
        return {"classification": INVESTIGATE, "reason": "purchase desirable but no same-broker funding is available; conditional until cash is available or a transfer is made."}
    if delta < -1e-6:
        if (proposed_weight or 0.0) <= 1e-6:
            return {"classification": EXIT, "reason": "target weight is zero; exit the position."}
        return {"classification": REDUCE, "reason": "target below current weight."}
    if perm in {"blocked", "requires_manual_review"} and expected.get("available"):
        return {"classification": INVESTIGATE, "reason": (names.get(permission_key) or {}).get("reason") or "manual review before adding capital; existing holding retained."}
    if expected.get("available"):
        if (proposed_weight or 0.0) < (current_weight or 0.0) - 1e-9:
            return {"classification": REDUCE, "reason": "target below current weight."}
        return {"classification": MAINTAIN, "reason": "purchase not justified at today's price; existing holding maintained."}
    return {"classification": MONITOR, "reason": "no action with a defensible expected benefit."}


def _with_meta(record, assessment, holding, asset_id, current_weight, target_weight, trades, counterfactual_gate, minimum_net_benefit_base, adversarial_review):
    trades_for_asset = _trade_for(trades, asset_id) if asset_id else []
    unfunded = _unfunded_for(trades, asset_id) if asset_id else []
    expected = assessment.get("expected_return_bounded") or {}
    gate = _gate_decision(expected, trades_for_asset, counterfactual_gate or {}, nav_area=(holding.get("value_base") or 0.0), minimum_net_benefit_base=minimum_net_benefit_base)
    gated = bool(gate.get("rejected"))
    if gated:
        record["classification"] = MAINTAIN if current_weight else MONITOR
        record["reason"] = gate["reason"]
        record["gated"] = True
        # A gated trade is not executable: drop it from the plan so the decision and the rebalance
        # stay consistent (no trade shown while the decision is "maintain"/"monitor").
        trades_for_asset = []
        unfunded = []
    listings = assessment.get("listings") or holding.get("listings") or []
    price = None
    price_ts = None
    for listing in listings:
        if listing.get("market_price") is not None:
            price = listing.get("market_price")
            price_ts = listing.get("price_date")
            break
    costs = sum((t.get("cost") or {}).get("total") or 0.0 for t in trades_for_asset)
    capital_change = sum(t.get("value_base") or 0.0 for t in trades_for_asset)
    record = {
        **record,
        "current_price": price,
        "current_price_timestamp": price_ts,
        "currency": assessment.get("price_currency") or (listings[0].get("currency") if listings else None),
        "current_weight": current_weight,
        "proposed_weight": target_weight,
        "acceptable_range": _acceptable_range(target_weight, current_weight),
        "capital_change_base": capital_change,
        "quantity": sum(t.get("quantity") or 0.0 for t in trades_for_asset) if trades_for_asset else None,
        "broker": (trades_for_asset[0].get("broker") if trades_for_asset else None),
        "funding": ([t.get("funding") for t in trades_for_asset if t.get("funding")] or None),
        "tax_lots": [t.get("lot_id") for t in trades_for_asset if t.get("lot_id")],
        "estimated_costs_base": costs,
        "expected_improvement": _expected_improvement(expected),
        "economic_rationale": _economic_rationale(assessment, record),
        "counter_thesis": _counter_thesis(assessment),
        "principal_risks": _principal_risks(assessment),
        "confidence": expected.get("confidence") or ((assessment.get("coverage") or {}).get("ratio")),
        "invalidation_conditions": _invalidation_conditions(assessment),
        "conditions_justifying_wait": _wait_conditions(assessment),
        "action_type": "monitor" if gated else ("immediate" if trades_for_asset and not unfunded else ("conditional" if unfunded else "monitor")),
        "unfunded": bool(unfunded),
        "expected_return_annual": expected.get("expected_return"),
        "expected_return_available": bool(expected.get("available")),
        "gate": gate,
    }
    if adversarial_review and record.get("issuer_id") in adversarial_review:
        record["adversarial_review"] = adversarial_review[record["issuer_id"]]
    return record


def build_decisions(
    base: dict,
    assessments: list[dict],
    permissions_by_issuer: dict[str, dict],
    trades: dict,
    *,
    target_weights: dict[str, float],
    portfolio_id: str | None = None,
    as_of: str | None = None,
    counterfactual_gate: dict | None = None,
    minimum_net_benefit_base: float = 0.0,
    adversarial_review: dict | None = None,
) -> dict:
    """Build one decision record per assessable security."""
    by_issuer = {str(a.get("issuer_id")): a for a in assessments if a.get("issuer_id")}
    held_asset_ids = dict((base.get("holdings") or {}).items())
    assessed_issuers = set(by_issuer)
    nav = _num(base.get("nav")) or 0.0
    decisions = []

    # The optimiser trade trades are keyed by asset id; precompute which assets have trades.
    traded_assets = {t.get("asset_id") for t in (trades or {}).get("trades") or []}
    for asset_id, holding in held_asset_ids.items():
        issuer_key = str(holding.get("issuer_id"))
        assessment = by_issuer.get(issuer_key) if issuer_key and issuer_key in assessed_issuers else None
        current_weight = ((holding.get("value_base") or 0.0) / nav) if nav else None
        target_weight = target_weights.get(asset_id) if target_weights else None
        if holding.get("restricted"):
            classification = {"classification": RESTRICTED, "reason": "restricted or inaccessible holding; never traded or used as funding."}
        elif asset_id in traded_assets:
            delta = sum(t.get("value_base") or 0.0 for t in _trade_for(trades, asset_id))
            classification = {
                "classification": INCREASE if delta > 0 else (EXIT if (target_weight or 0.0) <= 1e-6 else REDUCE),
                "reason": "deterministic optimiser target; new-capital eligibility is in the action permissions.",
            }
        elif assessment is None:
            classification = {
                "classification": INSUFFICIENT,
                "reason": "no company analysis/valuation; the holding is kept at its current weight (missing evidence is not health, and is never an automatic sell).",
            }
        else:
            classification = classify(assessment, permissions_by_issuer.get(issuer_key) or {}, trades, asset_id=asset_id, current_weight=current_weight, proposed_weight=target_weight)
        record = {
            "issuer_id": issuer_key or None,
            "ticker": (assessment or {}).get("ticker") or holding.get("symbol"),
            "name": (assessment or {}).get("issuer_name") or holding.get("name"),
            "classification": classification["classification"],
            "reason": classification.get("reason"),
        }
        if assessment is not None:
            with_meta = _with_meta(record, assessment, holding, asset_id, current_weight, target_weight, trades, counterfactual_gate, minimum_net_benefit_base, adversarial_review)
        else:
            with_meta = _with_meta(
                record,
                {"issuer_id": None, "ticker": holding.get("symbol"), "issuer_name": holding.get("name"), "status": "insufficient_evidence", "components": {}},
                holding,
                asset_id,
                current_weight,
                target_weight,
                trades,
                counterfactual_gate,
                minimum_net_benefit_base,
                adversarial_review,
            )
        decisions.append(with_meta)
    decisions.sort(key=lambda row: (row["classification"], -(abs(row.get("capital_change_base") or 0.0))))
    review = [row for row in decisions if row["classification"] == INVESTIGATE]
    funds = (trades or {}).get("unfunded_buys") or []
    return {
        "portfolio_id": portfolio_id,
        "as_of": as_of,
        "base_currency": base.get("base_currency") or "EUR",
        "decisions": decisions,
        "by_classification": _by_classification(decisions),
        "manual_review": review,
        "trade_summary": {
            "numbers_increase": len([row for row in decisions if row["classification"] == INCREASE]),
            "numbers_reduce": len([row for row in decisions if row["classification"] in {REDUCE, EXIT}]),
            "numbers_maintain": len([row for row in decisions if row["classification"] == MAINTAIN]),
            "numbers_insufficient": len([row for row in decisions if row["classification"] == INSUFFICIENT]),
            "funded_trades": len(trades.get("trades") or []),
            "unfunded_buys": len(funds),
        },
        "note": "Owning a company and buying more at today's price are decided separately. Every number is deterministic; AI review is advisory and never authorises an action.",
    }


def _by_classification(decisions: list[dict]) -> dict:
    counts = {name: 0 for name in CLASSIFICATIONS}
    for row in decisions:
        counts[row["classification"]] = counts.get(row["classification"], 0) + 1
    return counts


def _acceptable_range(proposed: float | None, current: float | None) -> dict | None:
    if proposed is None:
        return None
    width = max(0.005, proposed * 0.3)
    return {"low": max(0.0, proposed - width), "high": proposed + width}


def _expected_improvement(expected: dict) -> dict | None:
    if not expected.get("available"):
        return {"expected_return_annual": None, "note": "no defensible expected return"}
    return {
        "expected_return_annual": expected.get("expected_return"),
        "downside": expected.get("downside"),
        "upside": expected.get("upside"),
        "fundamental_component": expected.get("fundamental_component"),
        "convergence_component": expected.get("convergence_component"),
    }


def _economic_rationale(assessment: dict, classification: dict) -> str:
    components = assessment.get("components") or {}
    parts = []
    valuation = components.get("intrinsic_valuation") or {}
    if valuation.get("base_value_per_share") is not None:
        parts.append(f"intrinsic value {valuation.get('base_value_per_share'):.2f}")
    reverse = components.get("reverse_dcf") or {}
    implied = reverse.get("market_implied") or {}
    if implied:
        parts.append("market-implied expectations available")
    business = components.get("competitive_position") or {}
    if business.get("deterioration_signals"):
        parts.append(f"competitive deterioration: {', '.join(business['deterioration_signals'])}")
    parts.append(classification.get("reason", ""))
    return "; ".join(part for part in parts if part)


def _counter_thesis(assessment: dict) -> list[str]:
    items = []
    components = assessment.get("components") or {}
    red = components.get("red_flags") or {}
    if red.get("highest_severity") in {"high", "critical", "medium"}:
        items.append(f"red-flag severity {red.get('highest_severity')} requires review before adding capital")
    dispersion = components.get("method_dispersion") or {}
    if dispersion.get("dispersion_pct") and dispersion.get("dispersion_pct") > 0.5:
        items.append(f"valuation methods disagree by {dispersion.get('dispersion_pct'):.0%}")
    expected = assessment.get("expected_returns") or {}
    if not expected.get("distributions_available"):
        items.append("expected return excludes dividends/buybacks (not available)")
    if (components.get("management_integrity") or {}).get("serious_governance_findings"):
        items.append("serious governance findings present")
    return items


def _principal_risks(assessment: dict) -> list[str]:
    risks = []
    components = assessment.get("components") or {}
    econ = components.get("economic_exposure") or {}
    if econ.get("qualitative_weight") == "qualitative":
        risks.append("economic dependencies are partly qualitative")
    if ((components.get("valuation_uncertainty") or {}).get("uncertainty_band") or 0) >= 0.4:
        risks.append("wide valuation uncertainty band")
    if (components.get("red_flags") or {}).get("coverage_overall") != "fully_assessed":
        risks.append("research coverage is partial")
    return risks


def _invalidation_conditions(assessment: dict) -> list[str]:
    conditions = ["independent valuation revised materially downward", "critical red flag raised", "thesis invalidated by new filings"]
    return conditions


def _wait_conditions(assessment: dict) -> list[str]:
    return ["price reaches the conservative estimate with fundamental support", "manual review resolves open red flags", "missing cash distributions are obtained"]


def _gate_decision(expected: dict, trades_for_asset: list[dict], gate: dict, *, nav_area: float, minimum_net_benefit_base: float) -> dict:
    """Reject trades whose anticipated benefit is immaterial versus cost and uncertainty."""
    if not trades_for_asset:
        return {"rejected": False}
    expected_return = _num(expected.get("expected_return"))
    downside = _num(expected.get("downside"))
    if expected_return is None:
        return {"rejected": False}
    cost = sum((t.get("cost") or {}).get("total") or 0.0 for t in trades_for_asset)
    value = sum(abs(t.get("value_base") or 0.0) for t in trades_for_asset)
    uncertainty = abs(expected_return - (downside if downside is not None else expected_return))
    gross_benefit = expected_return * value
    net = gross_benefit - cost
    threshold = float(gate.get("min_net_benefit_base") or minimum_net_benefit_base)
    if value and value < float(gate.get("min_trade_value_base") or 0.0):
        return {"rejected": True, "reason": "trade below minimum material size"}
    if net <= threshold and cost >= 0.0 and uncertainty >= 0.0:
        return {"rejected": True, "reason": f"expected net benefit {net:.2f} is immaterial relative to cost {cost:.2f} and uncertainty", "net_benefit": net, "cost": cost}
    return {"rejected": False, "net_benefit": net, "cost": cost, "gross_benefit": gross_benefit, "uncertainty": uncertainty}


__all__ = [
    "CLASSIFICATIONS",
    "EXIT",
    "INCREASE",
    "INSUFFICIENT",
    "INVESTIGATE",
    "MAINTAIN",
    "MONITOR",
    "REDUCE",
    "RESTRICTED",
    "build_decisions",
    "classify",
]
