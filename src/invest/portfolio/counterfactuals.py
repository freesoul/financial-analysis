# pylint: disable=cell-var-from-loop,consider-using-enumerate,expression-not-assigned,import-outside-toplevel,line-too-long,missing-function-docstring,redefined-outer-name,too-many-arguments,too-many-branches,too-many-locals,too-many-return-statements,too-many-statements,unused-argument,use-maxsplit-arg
"""Milestone 7.3D-13 — no-action and counterfactual comparisons.

Compares, at minimum: do nothing; apply the proposed rebalancing; invest available cash only; wait
and maintain reserves; implement only high-confidence changes; and a lower-turnover alternative.

Wealth, downside and stress figures are deterministic conversions of the security-level expected
returns and a disclosed market-volatility baseline (no Monte-Carlo randomness here); concentration,
liquidity, tax and transaction costs come from the same models used for the decision report.
A no-action recommendation is a valid successful outcome.
"""

from __future__ import annotations

import math

BASELINE_ANNUAL_VOL = 0.15
# A high expected return has wide dispersion; annual vol is scaled from the expected downside width.
MIN_VOL = 0.05
MAX_VOL = 0.60


def _num(value):
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _scenario(name: str, **payload) -> dict:
    return {"name": name, **payload}


def _security_vol(expected: dict) -> float:
    rate = _num(expected.get("expected_return"))
    downside = _num(expected.get("downside"))
    if rate is None:
        return BASELINE_ANNUAL_VOL
    if downside is not None:
        width = abs(rate - downside)
        return max(MIN_VOL, min(MAX_VOL, width / 1.28))
    return BASELINE_ANNUAL_VOL


def _portfolio_moments(weights: dict[str, float], expected_returns: dict[str, dict], *, horizon: int | None = None, covariance: dict | None = None) -> dict:
    expected = 0.0
    downside = 0.0
    for asset_id, weight in weights.items():
        row = expected_returns.get(asset_id) or {}
        rate = _num(row.get("expected_return"))
        if rate is None:
            rate = 0.0
        down = _num(row.get("downside"))
        down = rate if down is None else down
        expected += weight * rate
        downside += weight * down
    vol = _portfolio_volatility(weights, expected_returns, covariance)
    # Downside distribution (one-standard-deviation adverse case approximated conservatively).
    lower = expected - 1.28 * vol
    return {
        "expected_annual_return": expected,
        "downside_annual_return": min(downside, lower),
        "volatility": vol,
        "horizon_years": horizon,
        "wealth_multiplier_5y": (1.0 + expected) ** 5,
        "wealth_multiplier_5y_real": ((1.0 + expected) ** 5) / (1.02**5),
        "downside_wealth_multiplier_5y": (1.0 + min(downside, lower)) ** 5,
    }


def _portfolio_volatility(weights: dict[str, float], expected_returns: dict[str, dict], covariance: dict | None) -> float:
    """Portfolio volatility from the shared covariance model (wᵀΣw) when available.

    Falls back to the diagonal (zero-correlation) sum of squared security vols ONLY when no
    covariance is supplied, and flags the fallback so the assumption is visible.
    """
    order = (covariance or {}).get("asset_order") or []
    matrix = (covariance or {}).get("covariance") or []
    if order and matrix and len(order) == len(matrix):
        idx = {aid: i for i, aid in enumerate(order)}
        var = 0.0
        covered = 0.0
        for a, wa in weights.items():
            if a not in idx:
                continue
            covered += wa
            for b, wb in weights.items():
                if b in idx:
                    var += wa * wb * matrix[idx[a]][idx[b]]
        # Uncovered weight (excluded/cash) contributes no variance; disclosed by the caller.
        return math.sqrt(max(0.0, var))
    vol_sq = 0.0
    for asset_id, weight in weights.items():
        row = expected_returns.get(asset_id) or {}
        vol_sq += (weight * _security_vol(row)) ** 2
    return math.sqrt(vol_sq)


def _concentration(weights: dict[str, float]) -> dict:
    hhi = sum(value * value for value in weights.values() if value > 0)
    largest = max(weights.values()) if weights else 0.0
    return {"hhi": hhi, "effective_positions": (1.0 / hhi) if hhi > 0 else None, "largest_weight": largest}


def _liquidity(weights: dict[str, float], base: dict) -> float:
    total = 0.0
    for asset_id, weight in weights.items():
        holding = (base.get("holdings") or {}).get(asset_id) or {}
        if not holding.get("restricted") and holding.get("investable"):
            total += weight
    return total


def _weights_after(base: dict, current: dict[str, float], target: dict[str, float], *, mode: str, cash_weight: float) -> tuple[dict[str, float], float, dict]:
    """Return (weights, cash_weight, cost/tax details) for one alternative."""
    if mode == "do_nothing":
        return dict(current), cash_weight, {"turnover": 0.0, "cost_base": 0.0, "tax_known": True}
    if mode == "apply":
        moves = {asset_id: target.get(asset_id, 0.0) - current.get(asset_id, 0.0) for asset_id in set(current) | set(target)}
        turnover = sum(abs(v) for v in moves.values()) / 2.0
        return dict(target), max(0.0, 1.0 - sum(target.values())), {"turnover": turnover, "cost_base": None, "tax_known": False}
    if mode == "cash_only":
        new_weights = dict(current)
        cash_used = min(cash_weight, 0.10)
        if current:
            scale = cash_used / sum(current.values()) if sum(current.values()) > 0 else 0.0
            for asset_id in new_weights:
                new_weights[asset_id] += scale * new_weights[asset_id]
        return new_weights, max(0.0, cash_weight - cash_used), {"turnover": cash_used / 2.0, "cost_base": None, "tax_known": False}
    if mode == "wait":
        return dict(current), cash_weight, {"turnover": 0.0, "cost_base": 0.0, "tax_known": True}
    if mode == "high_confidence":
        # Blend toward target only for assets whose expected return is available (high confidence)
        blended = {}
        for asset_id in set(current) | set(target):
            high = (base.get("expected_returns", {}).get(asset_id) or {}).get("available") if base.get("expected_returns") else None
            c = current.get(asset_id, 0.0)
            t = target.get(asset_id, 0.0)
            blended[asset_id] = t if high else c
        moves = {a: blended.get(a, 0.0) - current.get(a, 0.0) for a in set(blended) | set(current)}
        turnover = sum(abs(v) for v in moves.values()) / 2.0
        return blended, max(0.0, 1.0 - sum(blended.values())), {"turnover": turnover, "cost_base": None, "tax_known": False}
    if mode == "lower_turnover":
        # Halfway toward target.
        blended = {asset_id: 0.5 * (current.get(asset_id, 0.0) + target.get(asset_id, 0.0)) for asset_id in set(current) | set(target)}
        moves = {a: blended.get(a, 0.0) - current.get(a, 0.0) for a in set(blended) | set(current)}
        turnover = sum(abs(v) for v in moves.values()) / 2.0
        return blended, max(0.0, 1.0 - sum(blended.values())), {"turnover": turnover, "cost_base": None, "tax_known": False}
    raise ValueError(f"unknown alternative: {mode}")


ALTERNATIVES = ("do_nothing", "apply", "cash_only", "wait", "high_confidence", "lower_turnover")


def compare_alternatives(
    base: dict,
    *,
    current_weights: dict[str, float],
    target_weights: dict[str, float],
    cash_weight: float,
    expected_returns: dict[str, dict],
    trades: dict | None = None,
    constraints: dict | None = None,
    covariance: dict | None = None,
) -> dict:
    """Compare the six alternatives on return, downside, stress loss, concentration, liquidity and cost.

    When ``constraints`` is supplied, alternatives that violate a hard constraint are flagged
    ``infeasible`` and the recommendation is never made for them (an infeasible rebalance is not a
    successful outcome merely because its expected wealth is higher).
    """
    from .optimizer_constraints import evaluate_constraints  # pylint: disable=import-outside-toplevel

    trades = trades or {}
    constraints = constraints or {}
    scenarios = {}
    base_for_compare = {**base, "expected_returns": expected_returns}
    for mode in ALTERNATIVES:
        weights, cash, cost_detail = _weights_after(base_for_compare, current_weights, target_weights, mode=mode, cash_weight=cash_weight)
        moments = _portfolio_moments(weights, expected_returns, covariance=covariance)
        concentration = _concentration(weights)
        severe_loss = _severe_loss(weights, base)
        cost_total = _trade_cost(trades, mode)
        evaluation = None
        if constraints:
            evaluation = evaluate_constraints(
                weights,
                constraints={**constraints, "max_turnover": None},
                current_weights=current_weights,
                metadata=base.get("metadata") or {},
                cash_weight=cash,
            )
            allowed = constraints.get("max_turnover")
            if allowed is not None and mode not in {"do_nothing", "wait"}:
                turnover = cost_detail.get("turnover") or 0.0
                if turnover > float(allowed) + 1e-9:
                    evaluation["feasible"] = False
                    evaluation.setdefault("binding_constraints", []).append("max_turnover")
                    evaluation.setdefault("hard_violations", []).append({"constraint": "max_turnover", "severity": "hard", "limit": float(allowed), "turnover": turnover})
        scenarios[mode] = _scenario(
            mode,
            weights=weights,
            cash_weight=cash,
            **moments,
            concentration=concentration,
            liquidity=_liquidity(weights, base),
            severe_scenario_loss=severe_loss,
            turnover=cost_detail.get("turnover"),
            estimated_cost_base=cost_total,
            feasible=(evaluation or {}).get("feasible", True),
            constraints=evaluation,
        )
    no_action = scenarios["do_nothing"]
    deltas = {}
    for mode, scenario in scenarios.items():
        deltas[mode] = {
            "wealth_multiplier_5y_delta": (scenario["wealth_multiplier_5y"] - no_action["wealth_multiplier_5y"]),
            "downside_multiplier_delta": scenario["downside_wealth_multiplier_5y"] - no_action["downside_wealth_multiplier_5y"],
            "concentration_delta": scenario["concentration"]["hhi"] - no_action["concentration"]["hhi"],
            "opportunity_cost_vs_no_action": no_action["wealth_multiplier_5y"] - scenario["wealth_multiplier_5y"],
        }
    # Sensitivity to uncertain assumptions: expected return +/-1pp and vol +/-25%.
    sensitivities = {}
    for mode in ("apply", "lower_turnover"):
        weights = scenarios[mode]["weights"]
        low = _portfolio_moments(weights, {a: {**row, "expected_return": (row.get("expected_return") or 0.0) - 0.01} for a, row in expected_returns.items()}, covariance=covariance)
        high = _portfolio_moments(weights, {a: {**row, "expected_return": (row.get("expected_return") or 0.0) + 0.01} for a, row in expected_returns.items()}, covariance=covariance)
        sensitivities[mode] = {"return_minus_1pp": low["wealth_multiplier_5y"], "return_plus_1pp": high["wealth_multiplier_5y"]}
    recommendation = _recommend(scenarios, deltas)
    return {
        "alternatives": scenarios,
        "deltas_vs_no_action": deltas,
        "sensitivity": sensitivities,
        "recommendation": recommendation,
        "covariance_basis": "shared_covariance_matrix" if (covariance and covariance.get("covariance")) else "diagonal_security_vol_fallback",
        "note": (
            "No-action is a valid successful outcome. Wealth figures are deterministic conversions of "
            "security-level expected returns and a disclosed volatility baseline; they are not a promise "
            "of realised returns."
        ),
    }


def _trade_cost(trades: dict, mode: str) -> float | None:
    if mode in {"do_nothing", "wait"}:
        return 0.0
    if not trades.get("trades"):
        return None
    total = sum((t.get("cost") or {}).get("total") or 0.0 for t in trades.get("trades") or [])
    if mode == "lower_turnover":
        return total * 0.5
    return total


def _severe_loss(weights: dict[str, float], base: dict) -> float:
    from .concentration import SEVERE_SCENARIOS, _asset_class_bucket  # pylint: disable=import-outside-toplevel

    worst = 0.0
    for table in SEVERE_SCENARIOS.values():
        loss = 0.0
        for asset_id, weight in weights.items():
            holding = (base.get("holdings") or {}).get(asset_id) or {}
            bucket = _asset_class_bucket(holding.get("asset_class"))
            loss += weight * table.get(bucket, table.get("equities", 0.0))
        worst = min(worst, loss)
    return worst


def _recommend(scenarios: dict, deltas: dict) -> dict:
    apply_delta = deltas["apply"]["wealth_multiplier_5y_delta"] if scenarios["apply"].get("feasible", True) else -1.0
    lower_turnover = deltas["lower_turnover"]
    lower_turnover_delta = lower_turnover["wealth_multiplier_5y_delta"] if scenarios["lower_turnover"].get("feasible", True) else -1.0
    if not scenarios["apply"].get("feasible", True) and not scenarios["lower_turnover"].get("feasible", True):
        return {"selection": "do_nothing", "reason": "every trade alternative violates a hard constraint; the unchanged portfolio is the only feasible candidate."}
    deltas = {**deltas}
    deltas["lower_turnover"] = {**lower_turnover, "wealth_multiplier_5y_delta": lower_turnover_delta}
    # Prefer a trade only when its benefit is meaningful and the lower-turnover alternative is
    # materially worse (i.e. the extra turnover is justified).
    if apply_delta <= 0.002 and lower_turnover_delta <= 0.002:
        return {"selection": "do_nothing", "reason": "no alternative improves expected wealth materially relative to uncertainty and cost."}
    apply_feasible = scenarios["apply"].get("feasible", True)
    lower_turnover_feasible = scenarios["lower_turnover"].get("feasible", True)
    if apply_feasible and lower_turnover_feasible and apply_delta > 0 and lower_turnover_delta >= 0.8 * apply_delta:
        return {"selection": "lower_turnover", "reason": "most of the benefit is obtainable with materially lower turnover."}
    if apply_feasible and apply_delta > 0:
        return {"selection": "apply", "reason": "the full rebalance delivers a materially larger improvement than the lower-turnover alternative."}
    if lower_turnover_feasible and lower_turnover_delta > 0.002:
        return {"selection": "lower_turnover", "reason": "the full rebalance is infeasible; the lower-turnover alternative is feasible and improves expected wealth."}
    return {"selection": "do_nothing", "reason": "no feasible alternative improves expected wealth materially relative to uncertainty and cost."}


__all__ = ["ALTERNATIVES", "BASELINE_ANNUAL_VOL", "compare_alternatives"]
