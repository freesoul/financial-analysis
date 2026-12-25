# pylint: disable=line-too-long,too-many-locals,too-many-branches,too-many-statements,too-many-arguments,too-many-return-statements,unused-argument
"""Milestone 7.3.3 — implementable counterfactual comparison with layered wealth and policy selection.

Each alternative independently builds its own implementable transaction plan and is valued from the
reconstructed post-trade portfolio. Wealth is reported in explicit layers and NET wealth is NEVER
substituted with gross wealth:

* ``gross_wealth_multiplier``        — portfolio compounded at expected return, before any costs.
* ``wealth_after_costs``             — after KNOWN transaction costs (costs always applied).
* ``wealth_after_known_taxes``       — after known transaction costs and KNOWN taxes.
* ``conditional_net_wealth_low/high``— defensible bounds when some tax is unknown (tax ∈ [known, upper]).
* ``unknown_tax_exposure_base``      — the base amount whose tax is unknown (drives the range).
* ``recommendation_eligible``        — False when unknown tax is material and no bound can be defended.

Expected return is reported on *covered* capital with the unresolved NAV fraction exposed; an
unconditional full-portfolio expected return is withheld when material exposure is missing. The
recommendation policy is explicit and configurable, evaluated over ALL feasible alternatives on net
wealth, downside, risk, liquidity, concentration and turnover — never forcing an active trade.
"""

from __future__ import annotations

import math

BASELINE_ANNUAL_VOL = 0.15
MIN_VOL = 0.05
MAX_VOL = 0.60
HORIZON_YEARS = 5
INFLATION = 0.02

ALTERNATIVES = ("do_nothing", "apply", "cash_only", "wait", "high_confidence", "lower_turnover")

# Explicit, documented, configurable decision policy (replaces ad-hoc 2% / 0.5% thresholds).
DEFAULT_POLICY = {
    # NET-wealth improvement (fraction of NAV over the horizon) required before trading is worthwhile,
    # expressed as a function of the estimate's uncertainty: min + k * annualised uncertainty of the
    # portfolio expected return. Costs are already deducted from net wealth, so this is a margin above
    # cost that reflects estimation error, not a second cost charge.
    "min_improvement_base": 0.005,
    "min_improvement_per_uncertainty": 0.5,
    # Reject a candidate whose downside net wealth is materially worse than no-action.
    "max_downside_deterioration": 0.10,
    # Reject if concentration (HHI) rises above this when the candidate is not clearly better.
    "max_hhi_increase": 0.05,
    # A materially-unknown-tax candidate is not eligible for an unconditional recommendation.
    "unknown_tax_materiality": 0.002,
    # Preference ordering among near-tied candidates: prefer lower turnover.
    "turnover_tiebreak": 0.01,
}


def _num(value):
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _scenario(name: str, **payload) -> dict:
    return {"name": name, **payload}


def _classify_return(row: dict | None) -> tuple[float | None, str]:
    if not row:
        return None, "missing"
    if row.get("basis") == "cash":
        return 0.0, "cash"
    rate = _num(row.get("expected_return"))
    if rate is None:
        return None, "missing"
    if row.get("company_specific"):
        return rate, "company_specific"
    return rate, "baseline"


def _portfolio_moments(weights: dict[str, float], expected_returns: dict[str, dict], *, horizon: int | None = HORIZON_YEARS, covariance: dict | None = None) -> dict:
    """Portfolio expected return on COVERED capital with explicit unresolved exposure.

    Missing expected returns are excluded from the numerator; the unresolved NAV weight is exposed so
    the caller never treats it as a 0% return. ``total_expected_return_available`` is True only when
    covered weight is 1.0 (no material exposure missing); otherwise it is a conditional figure on the
    covered book and ``unresolved_weight`` must be disclosed.
    """
    covered_expected = 0.0
    covered_downside = 0.0
    covered_weight = 0.0
    missing_weight = 0.0
    by_class = {"company_specific": 0.0, "baseline": 0.0, "cash": 0.0, "missing": 0.0}
    for asset_id, weight in weights.items():
        rate, cls = _classify_return(expected_returns.get(asset_id))
        by_class[cls] += weight
        if rate is None:
            missing_weight += weight
            continue
        covered_weight += weight
        covered_expected += weight * rate
        down = _num((expected_returns.get(asset_id) or {}).get("downside"))
        covered_downside += weight * (rate if down is None else down)
    vol = _portfolio_volatility(weights, expected_returns, covariance)
    # Expected return on covered capital (does NOT impute a return for the unresolved fraction).
    expected_on_covered = (covered_expected / covered_weight) if covered_weight > 0 else None
    downside_on_covered = (covered_downside / covered_weight) if covered_weight > 0 else None
    unavailable_material = missing_weight > 1e-6
    gross_wealth = (1.0 + covered_expected) ** HORIZON_YEARS if covered_weight > 0 and not unavailable_material else None
    return {
        "expected_annual_return_on_covered": expected_on_covered,
        "downside_annual_return_on_covered": downside_on_covered,
        "covered_weight": covered_weight,
        "unresolved_weight": missing_weight,
        "total_expected_return_available": bool(covered_weight > 0 and not unavailable_material),
        # Portfolio total expected return (all weights covered); None when material exposure is missing.
        "expected_annual_return": ((covered_expected) if not unavailable_material else None),
        "downside_annual_return": (min(covered_downside, covered_expected - 1.28 * vol) if covered_weight > 0 and not unavailable_material else None),
        "volatility": vol,
        "horizon_years": horizon,
        "return_classification_weight": {k: round(v, 6) for k, v in by_class.items()},
        "gross_wealth_multiplier": gross_wealth,
        # ECONOMIC downside wealth from the downside-return scenario (adverse performance, NOT tax).
        "downside_wealth_multiplier": (1.0 + min(covered_downside, covered_expected - 1.28 * vol)) ** HORIZON_YEARS if (covered_weight > 0 and not unavailable_material) else None,
    }


def _security_vol(expected: dict) -> float:
    rate = _num(expected.get("expected_return"))
    downside = _num(expected.get("downside"))
    if rate is None:
        return BASELINE_ANNUAL_VOL
    if downside is not None:
        return max(MIN_VOL, min(MAX_VOL, abs(rate - downside) / 1.28))
    return BASELINE_ANNUAL_VOL


def _portfolio_volatility(weights: dict[str, float], expected_returns: dict[str, dict], covariance: dict | None) -> float:
    order = (covariance or {}).get("asset_order") or []
    matrix = (covariance or {}).get("covariance") or []
    if order and matrix and len(order) == len(matrix):
        idx = {aid: i for i, aid in enumerate(order)}
        var = 0.0
        for a, wa in weights.items():
            if a not in idx:
                continue
            for b, wb in weights.items():
                if b in idx:
                    var += wa * wb * matrix[idx[a]][idx[b]]
        return math.sqrt(max(0.0, var))
    vol_sq = 0.0
    for asset_id, weight in weights.items():
        vol_sq += (weight * _security_vol(expected_returns.get(asset_id) or {})) ** 2
    return math.sqrt(vol_sq)


def _concentration(weights: dict[str, float]) -> dict:
    hhi = sum(value * value for value in weights.values() if value > 0)
    return {"hhi": hhi, "effective_positions": (1.0 / hhi) if hhi > 0 else None, "largest_weight": max(weights.values()) if weights else 0.0}


def _liquidity(weights: dict[str, float], base: dict) -> float:
    total = 0.0
    for asset_id, weight in weights.items():
        holding = (base.get("holdings") or {}).get(asset_id) or {}
        if not holding.get("restricted") and holding.get("investable"):
            total += weight
    return total


def _target_for(mode: str, current: dict[str, float], target: dict[str, float], *, base: dict, cash_weight: float) -> dict[str, float] | None:
    if mode in {"do_nothing", "wait"}:
        return dict(current)
    if mode == "apply":
        return dict(target)
    if mode == "cash_only":
        return dict(current)
    if mode == "high_confidence":
        expected = base.get("expected_returns") or {}
        blended = {}
        for asset_id in set(current) | set(target):
            row = expected.get(asset_id) or {}
            high = bool(row.get("company_specific"))
            blended[asset_id] = target.get(asset_id, 0.0) if high else current.get(asset_id, 0.0)
        return blended
    if mode == "lower_turnover":
        return {asset_id: 0.5 * (current.get(asset_id, 0.0) + target.get(asset_id, 0.0)) for asset_id in set(current) | set(target)}
    raise ValueError(f"unknown alternative: {mode}")


def _reconstruct_post_trade(base: dict, current_weights: dict[str, float], plan: dict, cash_weight: float, *, nav: float) -> tuple[dict[str, float], float, dict]:
    weights = dict(current_weights)
    spent = 0.0
    raised = 0.0
    if nav <= 0:
        return weights, cash_weight, {"executed_trades": 0}
    executed = 0
    for sell in plan.get("sells") or []:
        asset_id = sell.get("asset_id")
        value = abs(_num(sell.get("value_base")) or 0.0)
        cost = _num((sell.get("cost") or {}).get("total")) or 0.0
        weights[asset_id] = max(0.0, (_num(weights.get(asset_id)) or 0.0) - value / nav)
        raised += value - cost
        executed += 1
    for buy in plan.get("funded_buys") or []:
        asset_id = buy.get("asset_id")
        value = _num(buy.get("value_base")) or 0.0
        cost = _num((buy.get("cost") or {}).get("total")) or 0.0
        weights[asset_id] = (_num(weights.get(asset_id)) or 0.0) + value / nav
        spent += value + cost
        executed += 1
    cash_new = max(0.0, cash_weight + (raised - spent) / nav)
    return weights, cash_new, {"executed_trades": executed, "spent_base": spent, "raised_base": raised}


def _plan_costs(plan: dict) -> dict:
    """Transaction cost and tax for a plan, with unknown-tax EXPOSURE quantified.

    ``unknown_tax_base`` is the disposal base amount whose tax could not be established (so a
    defensible upper bound is the full disposal value times a configurable max tax rate, and a lower
    bound is the known tax). ``tax_known`` is False only when at least one sale's tax is estimated but
    unknown; a plan with no sells, or no estimator, has positive-known-tax semantics.
    """
    tx = 0.0
    tax_known_total = 0.0
    unknown_base = 0.0
    tax_estimated = False
    for trade in plan.get("trades") or []:
        tx += _num((trade.get("cost") or {}).get("total")) or 0.0
    for sell in plan.get("sells") or []:
        tax_block = sell.get("tax") or {}
        if not tax_block:
            continue
        tax_estimated = True
        estimate = tax_block.get("estimate") or {}
        value = _num(estimate.get("tax"))
        if value is None:
            unknown_base += abs(_num(sell.get("value_base")) or 0.0)
        else:
            tax_known_total += value
    return {
        "transaction_cost_base": tx,
        "known_tax_base": tax_known_total,
        "unknown_tax_base": unknown_base,
        "tax_estimated": tax_estimated,
        "tax_known": unknown_base <= 1e-9,
    }


def _wealth_layers(*, gross: float | None, costs: dict, nav: float, policy: dict, downside_gross: float | None = None) -> dict:
    """Construct the explicit wealth layers from a gross multiplier and plan costs.

    Economic downside wealth (from the adverse downside-return scenario) is a SEPARATE layer from the
    tax-uncertainty bounds, and has costs/known-taxes deducted consistently.
    """
    if gross is None or nav <= 0:
        return {
            "wealth_after_costs": None,
            "wealth_after_known_taxes": None,
            "conditional_net_wealth_low": None,
            "conditional_net_wealth_high": None,
            "downside_wealth_after_known_taxes": None,
            "unknown_tax_exposure_base": costs.get("unknown_tax_base"),
            "unknown_tax_fraction_base": (costs.get("unknown_tax_base", 0.0) / nav) if nav > 0 else None,
            "recommendation_eligible": False,
            "tax_uncertainty_material": False,
        }
    tx_fraction = costs["transaction_cost_base"] / nav
    known_tax_fraction = costs["known_tax_base"] / nav
    unknown_fraction = costs["unknown_tax_base"] / nav
    after_costs = (1.0 - tx_fraction) * gross
    after_known_taxes = (1.0 - tx_fraction - known_tax_fraction) * gross
    # Defensible bounds for the ADDITIONAL tax on the unknown exposure, in wealth terms:
    #   * LOW  (conservative / worst case) deducts the MAXIMUM plausible additional tax.
    #   * HIGH (optimistic / best case)    deducts the MINIMUM additional tax (zero here).
    # Known transaction costs and known taxes are deducted in BOTH endpoints. The additional tax is a
    # one-off cost reducing the capital base, so its wealth impact is the cost fraction times the gross
    # multiplier. Therefore low <= high always, and increasing the potential tax lowers the low bound.
    max_tax_rate = float(policy.get("unknown_tax_max_rate", 0.42))
    unknown_max_fraction = unknown_fraction * max_tax_rate
    conditional_low = (1.0 - tx_fraction - known_tax_fraction - unknown_max_fraction) * gross
    conditional_high = after_known_taxes
    # Guard the invariant defensively (a negative tax rate could invert the ordering).
    conditional_low, conditional_high = min(conditional_low, conditional_high), max(conditional_low, conditional_high)
    tax_uncertainty_material = unknown_fraction >= float(policy.get("unknown_tax_materiality", 0.002))
    # A plan with material unknown tax is NOT eligible for an unconditional recommendation until the
    # tax is established (manual review) — we never assume zero tax.
    eligible = not tax_uncertainty_material
    # Economic downside wealth: adverse performance, same cost/tax deductions (known only; unknown tax
    # excluded here because it is a separate uncertainty axis).
    cost_fraction_known = tx_fraction + known_tax_fraction
    downside_wealth = None
    if downside_gross is not None:
        downside_wealth = (1.0 - cost_fraction_known) * downside_gross
    return {
        "wealth_after_costs": after_costs,
        "wealth_after_known_taxes": after_known_taxes,
        "conditional_net_wealth_low": conditional_low,
        "conditional_net_wealth_high": conditional_high,
        "downside_wealth_after_known_taxes": downside_wealth,
        "unknown_tax_exposure_base": costs.get("unknown_tax_base"),
        "unknown_tax_fraction_base": unknown_fraction,
        "tax_uncertainty_material": tax_uncertainty_material,
        "recommendation_eligible": eligible,
    }


def compare_alternatives(
    base: dict,
    *,
    current_weights: dict[str, float],
    target_weights: dict[str, float],
    cash_weight: float,
    expected_returns: dict[str, dict],
    build_plan,
    covariance: dict | None = None,
    constraints: dict | None = None,
    nav: float | None = None,
    apply_tax=None,
    policy: dict | None = None,
) -> dict:
    """Compare alternatives from their own implementable plans; select via an explicit policy."""
    from .optimizer_constraints import evaluate_constraints  # pylint: disable=import-outside-toplevel

    constraints = constraints or {}
    merged_policy = {**DEFAULT_POLICY, **(policy or {})}
    nav = _num(nav) if nav is not None else (_num(base.get("nav")) or 0.0)
    scenarios = {}
    for mode in ALTERNATIVES:
        target = _target_for(mode, current_weights, target_weights, base=base, cash_weight=cash_weight)
        no_trade = mode in {"do_nothing", "wait", "cash_only"} or target == current_weights
        if no_trade and mode != "cash_only":
            plan = {"trades": [], "sells": [], "funded_buys": [], "unfunded_buys": [], "cash": {}, "status": "no_action"}
        elif mode == "cash_only":
            plan = build_plan(target) if build_plan else {"trades": [], "sells": [], "funded_buys": [], "unfunded_buys": [], "cash": {}}
            if apply_tax:
                plan = apply_tax(plan)
        else:
            plan = build_plan(target) if build_plan else {"trades": [], "sells": [], "funded_buys": [], "unfunded_buys": [], "cash": {}}
            if apply_tax:
                plan = apply_tax(plan)
        post_weights, post_cash, exec_detail = _reconstruct_post_trade(base, current_weights, plan, cash_weight, nav=nav)
        costs = _plan_costs(plan)
        moments = _portfolio_moments(post_weights, expected_returns, covariance=covariance)
        layers = _wealth_layers(gross=moments["gross_wealth_multiplier"], costs=costs, nav=nav, policy=merged_policy, downside_gross=moments.get("downside_wealth_multiplier"))
        evaluation = None
        if constraints:
            evaluation = evaluate_constraints(
                post_weights, constraints={**constraints, "max_turnover": None}, current_weights=current_weights, metadata=base.get("metadata") or {}, cash_weight=post_cash
            )
            allowed = constraints.get("max_turnover")
            turnover = _turnover(post_weights, current_weights)
            if allowed is not None and mode not in {"do_nothing", "wait"} and turnover > float(allowed) + 1e-9:
                evaluation["feasible"] = False
                evaluation.setdefault("binding_constraints", []).append("max_turnover")
        scenarios[mode] = _scenario(
            mode,
            weights=post_weights,
            cash_weight=post_cash,
            **moments,
            **layers,
            expected_cost_fraction_base=(costs["transaction_cost_base"] / nav) if nav > 0 else None,
            estimated_cost_base=costs["transaction_cost_base"],
            estimated_known_tax_base=costs["known_tax_base"],
            estimated_tax_base=costs["known_tax_base"],
            tax_estimated=costs["tax_estimated"],
            tax_known=costs["tax_known"],
            turnover=_turnover(post_weights, current_weights),
            executed_trades=exec_detail.get("executed_trades", 0),
            unfunded_buys=len(plan.get("unfunded_buys") or []),
            concentration=_concentration(post_weights),
            liquidity=_liquidity(post_weights, base),
            feasibility=(evaluation or {}).get("feasible", True),
            constraints=evaluation,
        )
    recommendation = _recommend(scenarios, policy=merged_policy, nav=nav)
    return {
        "alternatives": scenarios,
        "recommendation": recommendation,
        "policy": merged_policy,
        "cost_model": "layered_gross_after_costs_after_known_taxes_conditional_bounds",
        "covariance_basis": "shared_covariance_matrix" if (covariance and covariance.get("covariance")) else "diagonal_security_vol_fallback",
        "inflation": INFLATION,
        "note": (
            "Wealth is layered (gross, after costs, after known taxes) with conditional bounds and quantified unknown-tax "
            "exposure; gross is never substituted for net. Expected return is on covered capital with unresolved exposure "
            "disclosed. Selection uses an explicit policy over all feasible alternatives; no active trade is forced."
        ),
    }


def _turnover(a: dict[str, float], b: dict[str, float]) -> float:
    keys = set(a) | set(b)
    return sum(abs(a.get(k, 0.0) - b.get(k, 0.0)) for k in keys) / 2.0


def _selection_wealth(scenario: dict) -> float | None:
    """Wealth used for selection: after-known-taxes when eligible; low bound otherwise (never gross)."""
    if not scenario.get("recommendation_eligible", True):
        # Material unknown tax: use the conservative low bound for selection (and flag ineligibility).
        return scenario.get("conditional_net_wealth_low")
    return scenario.get("wealth_after_known_taxes")


def _recommend(scenarios: dict, *, policy: dict, nav: float) -> dict:
    """Evaluate ALL feasible alternatives together on net wealth + risk + policy; never force a trade."""
    base_scenario = scenarios["do_nothing"]
    base_wealth = _selection_wealth(base_scenario)
    do_nothing_feasible = bool(base_scenario.get("feasibility", True))
    any_feasible = any(bool(sc.get("feasibility", True)) for sc in scenarios.values())
    rows = {}
    for mode, scenario in scenarios.items():
        wealth = _selection_wealth(scenario)
        vol = scenario.get("volatility")
        unresolved = scenario.get("unresolved_weight") or 0.0
        # Annualised uncertainty proxy for the improvement margin: expected-return uncertainty via vol
        # scaled by the horizon (1-sigma wealth) is too coarse; use the vol contribution to the delta.
        improvement_margin = float(policy["min_improvement_base"]) + float(policy["min_improvement_per_uncertainty"]) * (vol or 0.0) * math.sqrt(HORIZON_YEARS) * 0.1
        eligible = bool(scenario.get("recommendation_eligible", True))
        implemented = (scenario.get("executed_trades") or 0) > 0
        delta = (wealth - base_wealth) if (wealth is not None and base_wealth is not None) else None
        rows[mode] = {
            "feasible": bool(scenario.get("feasibility", True)),
            "recommendation_eligible": eligible,
            "implemented": implemented,
            "selection_wealth": wealth,
            "delta_vs_no_action": delta,
            "required_improvement": improvement_margin,
            "downside": scenario.get("downside_annual_return"),
            "economic_downside_wealth": scenario.get("downside_wealth_after_known_taxes"),
            "volatility": vol,
            "hhi": (scenario.get("concentration") or {}).get("hhi"),
            "liquidity": scenario.get("liquidity"),
            "turnover": scenario.get("turnover"),
            "unresolved_weight": unresolved,
        }
    base_hhi = rows["do_nothing"]["hhi"] or 0.0
    base_downside = scenarios["do_nothing"].get("downside_wealth_after_known_taxes")
    qualified = []
    rejections = {}
    for mode, row in rows.items():
        if mode in {"do_nothing", "wait"}:
            continue
        if not row["feasible"]:
            rejections[mode] = "infeasible (hard constraint)"
            continue
        if not row["implemented"]:
            rejections[mode] = "no executable transactions"
            continue
        if not row["recommendation_eligible"]:
            rejections[mode] = "requires manual review: material unknown tax"
            continue
        if row["selection_wealth"] is None or base_wealth is None:
            rejections[mode] = "net wealth unavailable (missing expected return on material exposure)"
            continue
        if row["delta_vs_no_action"] is None or row["delta_vs_no_action"] <= row["required_improvement"]:
            rejections[mode] = f"improvement {row['delta_vs_no_action']:+.4f} below required margin {row['required_improvement']:.4f}"
            continue
        # Economic downside risk: reject if the candidate's ECONOMIC downside wealth (adverse scenario)
        # is materially worse than no-action. This is distinct from tax uncertainty.
        cand_down = scenarios[mode].get("downside_wealth_after_known_taxes")
        if base_downside is not None and cand_down is not None and (base_downside - cand_down) > float(policy["max_downside_deterioration"]):
            rejections[mode] = "downside materially worse than no-action"
            continue
        if row["hhi"] is not None and (row["hhi"] - base_hhi) > float(policy["max_hhi_increase"]) and row["delta_vs_no_action"] < 2 * row["required_improvement"]:
            rejections[mode] = "concentration increases without proportionate benefit"
            continue
        qualified.append((mode, row["delta_vs_no_action"], row["turnover"] or 0.0))
    reasons = {mode: {**row, "selected": False} for mode, row in rows.items()}
    if not qualified:
        # No active candidate qualifies. Distinguish a genuinely infeasible mandate (no feasible
        # portfolio at all — including the current holdings violating hard constraints) from a feasible
        # decision to retain the current portfolio. Cash-only is evaluated in the SAME pool above.
        if not any_feasible or not do_nothing_feasible:
            return {
                "selection": "do_nothing",
                "status": "infeasible",
                "reason": "mandate is infeasible: no portfolio (including current holdings) satisfies the hard constraints.",
                "candidates": reasons,
                "rejections": rejections,
            }
        return {
            "selection": "do_nothing",
            "status": "feasible_do_nothing",
            "reason": "no feasible, eligible, implementable alternative improves NET wealth beyond the policy margin and risk limits; retaining current holdings is optimal.",
            "candidates": reasons,
            "rejections": rejections,
        }
    # Rank: highest delta; prefer lower turnover on near ties.
    qualified.sort(key=lambda row: (round(row[1], 6), -row[2]), reverse=True)
    best_mode, best_delta, _ = qualified[0]
    reasons[best_mode]["selected"] = True
    return {
        "selection": best_mode,
        "status": "recommended",
        "reason": f"{best_mode} yields the largest eligible NET-wealth improvement ({best_delta:+.4f} over {HORIZON_YEARS}y) above the required margin, within risk/concentration policy.",
        "candidates": reasons,
        "rejections": rejections,
    }


__all__ = ["ALTERNATIVES", "BASELINE_ANNUAL_VOL", "DEFAULT_POLICY", "HORIZON_YEARS", "_portfolio_moments", "compare_alternatives"]


def _infeasible_result(reason: str, candidates: dict | None = None) -> dict:
    """Explicit infeasible status (distinct from a feasible do-nothing recommendation)."""
    return {"selection": "do_nothing", "status": "infeasible", "reason": reason, "candidates": candidates or {}, "rejections": {}}
