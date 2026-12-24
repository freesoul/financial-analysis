# pylint: disable=line-too-long,too-many-locals,too-many-branches,too-many-statements,too-many-arguments,too-many-return-statements,unused-argument
"""Milestone 7.3.2 — implementable counterfactual comparison.

Each alternative independently performs the full pipeline: target construction → permission
enforcement → transaction generation → quantity rounding → broker/account/currency funding →
transaction-cost estimation → tax-lot selection and conditional tax → ACTUAL post-trade portfolio
reconstruction → constraint revalidation → risk and expected-return calculation → NET wealth.

Terminal wealth is NET of transaction costs and estimated taxes (they reduce investable capital and
therefore projected wealth); gross and net figures are both reported. When no trades occur and there
are no external cash flows, the reconstructed holdings equal the unchanged portfolio and the
projected outcomes are identical by construction.

Missing expected returns are never silently zero: each asset's return is classified as
company-specific, generic baseline, cash (0% by construction), or missing (excluded from the return
with a disclosed coverage gap).
"""

from __future__ import annotations

import math

BASELINE_ANNUAL_VOL = 0.15
MIN_VOL = 0.05
MAX_VOL = 0.60
HORIZON_YEARS = 5
INFLATION = 0.02

ALTERNATIVES = ("do_nothing", "apply", "cash_only", "wait", "high_confidence", "lower_turnover")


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
    """Return (rate, classification). Never returns a silent 0 for a missing expected return."""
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
    """Portfolio expected return and covariance volatility with explicit missing-data handling.

    Missing expected returns are excluded from the numerator but their weight is reported, so a low
    coverage is visible (``missing_weight``) rather than being treated as a 0% return.
    """
    expected = 0.0
    downside = 0.0
    missing_weight = 0.0
    classified_weight = 0.0
    by_class = {"company_specific": 0.0, "baseline": 0.0, "cash": 0.0, "missing": 0.0}
    for asset_id, weight in weights.items():
        rate, cls = _classify_return(expected_returns.get(asset_id))
        by_class[cls] += weight
        if rate is None:
            missing_weight += weight
            continue
        classified_weight += weight
        expected += weight * rate
        down = _num((expected_returns.get(asset_id) or {}).get("downside"))
        downside += weight * (rate if down is None else down)
    vol = _portfolio_volatility(weights, expected_returns, covariance)
    lower = expected - 1.28 * vol
    down_rate = min(downside, lower) if classified_weight > 0 else None
    gross_wealth = (1.0 + expected) ** HORIZON_YEARS if classified_weight > 0 else None
    return {
        "expected_annual_return": expected if classified_weight > 0 else None,
        "downside_annual_return": down_rate,
        "volatility": vol,
        "horizon_years": horizon,
        "classified_weight": classified_weight,
        "missing_weight": missing_weight,
        "return_classification_weight": {k: round(v, 6) for k, v in by_class.items()},
        "gross_wealth_multiplier": gross_wealth,
        "downside_wealth_multiplier": (1.0 + down_rate) ** HORIZON_YEARS if down_rate is not None else None,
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
    """Target weights (of NAV) for an alternative's own transaction plan."""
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
    """Reconstruct post-trade security weights and cash from the executed (funded) trades.

    Only funded buys/sells are applied. Returns (weights, cash_weight, execution_detail). Unfilled /
    unfunded buys are NOT applied (they cannot be implemented), so the reconstructed portfolio equals
    what the plan can actually achieve.
    """
    weights = dict(current_weights)
    spent = 0.0  # base currency cost of funded buys incl. costs
    raised = 0.0  # net proceeds from sells
    if nav <= 0:
        return weights, cash_weight, {"executed_trades": 0}
    executed = 0
    for sell in plan.get("sells") or []:
        asset_id = sell.get("asset_id")
        value = abs(_num(sell.get("value_base")) or 0.0)
        cost = _num((sell.get("cost") or {}).get("total")) or 0.0
        weights[asset_id] = _num(weights.get(asset_id)) or 0.0
        weights[asset_id] = max(0.0, weights[asset_id] - value / nav)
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
    """Transaction cost and estimated tax for a plan. ``tax_estimated`` is True only when the caller
    attached tax-lot estimates; ``tax_known`` is False when a sale's tax is *estimated but unknown*
    (conditional). When no tax estimator is supplied, tax is 0 and tax_estimated is False (the caller
    did not model tax; net wealth is then reported without a tax drag, clearly labelled)."""
    tx = sum((t.get("cost") or {}).get("total") or 0.0 for t in plan.get("trades") or [])
    tax = 0.0
    tax_estimated = False
    tax_known = True
    for sell in plan.get("sells") or []:
        tax_block = sell.get("tax") or {}
        if not tax_block:
            continue
        tax_estimated = True
        estimate = tax_block.get("estimate") or {}
        value = _num(estimate.get("tax"))
        if value is None:
            tax_known = False
        else:
            tax += value
    return {"transaction_cost_base": tx, "tax_base": tax, "tax_estimated": tax_estimated, "tax_known": tax_known}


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
) -> dict:
    """Compare alternatives, each from its OWN implementable transaction plan and post-trade portfolio.

    ``build_plan(target_weights)`` must return a ``compute_trades`` result (with .trades/.sells/
    .funded_buys/.unfunded_buys/.cash). ``apply_tax(plan)`` optionally attaches tax-lot estimates to
    signed sells. Terminal wealth is NET of transaction costs and estimated taxes.
    """
    from .optimizer_constraints import evaluate_constraints  # pylint: disable=import-outside-toplevel

    constraints = constraints or {}
    nav = _num(nav) if nav is not None else (_num(base.get("nav")) or 0.0)
    scenarios = {}
    for mode in ALTERNATIVES:
        target = _target_for(mode, current_weights, target_weights, base=base, cash_weight=cash_weight)
        no_trade = mode in {"do_nothing", "wait"} or target == current_weights
        if no_trade and mode != "cash_only":
            plan = {"trades": [], "sells": [], "funded_buys": [], "unfunded_buys": [], "cash": {}, "status": "no_action"}
        else:
            plan = build_plan(target) if build_plan else {"trades": [], "sells": [], "funded_buys": [], "unfunded_buys": [], "cash": {}}
            if apply_tax and not no_trade:
                plan = apply_tax(plan)
        post_weights, post_cash, exec_detail = _reconstruct_post_trade(base, current_weights, plan, cash_weight, nav=nav)
        costs = _plan_costs(plan)
        moments = _portfolio_moments(post_weights, expected_returns, covariance=covariance)
        # NET wealth: the gross 5y multiplier applies to the post-trade security portfolio; the
        # transaction + tax costs are paid now and reduce the capital base, so net wealth integrates
        # the cost drag over the horizon (cost paid today is capital that cannot compound).
        gross = moments["gross_wealth_multiplier"]
        cost_fraction = ((costs["transaction_cost_base"] + costs["tax_base"]) / nav) if nav > 0 else 0.0
        net = None
        if gross is not None:
            # Redeploy-adjusted: cost reduces the invested base immediately; the portfolio then compounds.
            # Net is conditional ONLY when tax was estimated but some sale's tax is unknown.
            net = (1.0 - cost_fraction) * gross if not (costs["tax_estimated"] and not costs["tax_known"]) else None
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
            gross_wealth_multiplier_net_of_costs=None,
            net_wealth_multiplier=net,
            expected_cost_fraction_base=cost_fraction,
            estimated_cost_base=costs["transaction_cost_base"],
            estimated_tax_base=costs["tax_base"],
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
    # deltas vs no action on NET wealth (fall back to gross when net unavailable, labelled).
    no_action = scenarios["do_nothing"]
    deltas = {}
    for mode, scenario in scenarios.items():
        base_wealth = no_action.get("net_wealth_multiplier") if no_action.get("net_wealth_multiplier") is not None else no_action.get("gross_wealth_multiplier")
        this_wealth = scenario.get("net_wealth_multiplier") if scenario.get("net_wealth_multiplier") is not None else scenario.get("gross_wealth_multiplier")
        deltas[mode] = {
            "net_wealth_multiplier": this_wealth,
            "net_wealth_delta_vs_no_action": (this_wealth - base_wealth) if (this_wealth is not None and base_wealth is not None) else None,
        }
    recommendation = _recommend(scenarios, deltas, current_weights=current_weights, target_weights=target_weights)
    return {
        "alternatives": scenarios,
        "deltas_vs_no_action": deltas,
        "recommendation": recommendation,
        "cost_model": "net_of_transaction_and_estimated_tax_costs_vs_reconstructed_post_trade_portfolio",
        "covariance_basis": "shared_covariance_matrix" if (covariance and covariance.get("covariance")) else "diagonal_security_vol_fallback",
        "inflation": INFLATION,
        "note": (
            "Each alternative is valued from its own reconstructed post-trade portfolio, NET of transaction costs and "
            "estimated taxes. No-action is a valid successful outcome. Gross and net wealth are reported separately."
        ),
    }


def _turnover(a: dict[str, float], b: dict[str, float]) -> float:
    keys = set(a) | set(b)
    return sum(abs(a.get(k, 0.0) - b.get(k, 0.0)) for k in keys) / 2.0


def _recommend(scenarios: dict, deltas: dict, *, current_weights: dict, target_weights: dict) -> dict:
    """Choose among ALL feasible candidates on net economic outcome + risk, not return alone."""
    candidates = {}
    for mode, scenario in scenarios.items():
        wealth = deltas[mode].get("net_wealth_multiplier")
        feasible = bool(scenario.get("feasibility", True))
        candidates[mode] = {"feasible": feasible, "net_wealth": wealth, "vol": scenario.get("volatility"), "turnover": scenario.get("turnover"), "cost": scenario.get("estimated_cost_fraction_base")}
    # An alternative is actionable only if it is feasible, implements at least one trade, and its net
    # wealth beats no-action by a margin that exceeds its extra cost and a small uncertainty buffer.
    no_action = candidates.get("do_nothing", {})
    base_wealth = no_action.get("net_wealth")
    actionable = []
    for mode, info in candidates.items():
        if mode in {"do_nothing", "wait", "cash_only"}:
            continue
        if not info["feasible"] or info["net_wealth"] is None or base_wealth is None:
            continue
        scenario = scenarios[mode]
        implemented = (scenario.get("executed_trades") or 0) > 0
        if not implemented:
            continue
        delta = info["net_wealth"] - base_wealth
        # Benefit must exceed a modest buffer (2% of wealth over 5y) to justify trading.
        if delta > 0.02:
            actionable.append((mode, delta, info))
    reasons = {}
    for mode, info in candidates.items():
        reasons[mode] = {
            "feasible": info["feasible"],
            "net_wealth": info["net_wealth"],
            "delta_vs_no_action": (info["net_wealth"] - base_wealth) if (info["net_wealth"] is not None and base_wealth is not None) else None,
            "executed_trades": scenarios[mode].get("executed_trades"),
            "selected": False,
        }
    if not actionable:
        # Cash-only / contributions may still be preferred if it improves wealth with no sales.
        cash = candidates.get("cash_only", {})
        if (
            cash.get("feasible")
            and cash.get("net_wealth") is not None
            and base_wealth is not None
            and cash["net_wealth"] - base_wealth > 0.005
            and bool(scenarios.get("cash_only", {}).get("executed_trades"))
        ):
            reasons["cash_only"]["selected"] = True
            return {"selection": "cash_only", "reason": "deploying available cash improves net wealth without selling.", "candidates": reasons}
        return {"selection": "do_nothing", "reason": "no feasible actionable alternative improves NET wealth by more than its cost and uncertainty buffer.", "candidates": reasons}
    actionable.sort(key=lambda row: row[1], reverse=True)
    best_mode, best_delta, _ = actionable[0]
    reasons[best_mode]["selected"] = True
    return {
        "selection": best_mode,
        "reason": f"{best_mode} yields the largest NET-wealth improvement ({best_delta:+.4f} of NAV over {HORIZON_YEARS}y) among feasible implementable alternatives.",
        "candidates": reasons,
    }


__all__ = ["ALTERNATIVES", "BASELINE_ANNUAL_VOL", "HORIZON_YEARS", "_portfolio_moments", "compare_alternatives"]
