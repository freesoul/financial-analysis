# pylint: disable=line-too-long
"""Milestone 7.2 reliability — transparent strategic recommendation selection.

The earlier code always returned the ``reference`` mix as the recommendation. This module
evaluates every candidate allocation (all nine methodologies **plus the current unchanged
portfolio**) on a balanced set of criteria aligned to the investor's objectives, and
selects the preferred one with an explicit accept/reject rationale per candidate. It does
not force a change: the current portfolio (and the reference) can win. It is not a
return- or Sharpe-maximiser — objective fit, downside, drawdown, liquidity, concentration,
implementation cost, estimation robustness and turnover all participate, and violations
(infeasible drawdown, constraint breach) disqualify a candidate.
"""

from __future__ import annotations

from .constraints import assess_drawdown

# Criteria weights (sum ~1). Downside/objective fit dominate; raw return is deliberately muted.
CRITERIA_WEIGHTS = {
    "objective_fit": 0.28,  # drawdown within tolerance + real return + liquidity
    "downside_robustness": 0.22,  # downside CMA and worst stress
    "drawdown": 0.18,  # simulated drawdown vs tolerance
    "estimation_robustness": 0.12,  # sensitivity to return/vol error
    "concentration": 0.08,  # concentration penalty
    "implementation_cost": 0.07,  # turnover/cost
    "expected_return": 0.05,  # present but low weight (not a return maximiser)
}


def _score_higher_better(value: float, lo: float, hi: float) -> float:
    if hi == lo:
        return 0.5
    return max(0.0, min(1.0, (value - lo) / (hi - lo)))


def _score_lower_better(value: float, lo: float, hi: float) -> float:
    return 1.0 - _score_higher_better(value, lo, hi)


def evaluate_candidates(
    candidates: dict[str, dict],
    *,
    profile: dict,
    cmas: dict,
    horizon: int,
    mu_central: dict[str, float],
    mu_down: dict[str, float],
    vol: dict[str, float],
    inflation: float,
    current_weights: dict[str, float] | None = None,
    include_current: bool = True,
) -> dict:
    """Evaluate and rank candidate allocations; return the selected one with rationale.

    ``candidates`` maps method name -> {"weights": {...}}. The current portfolio is added as
    the ``current`` candidate. Each candidate is scored on the criteria; disqualified
    candidates (drawdown tolerance violated, constraint breach, infeasible) are rejected
    with a reason and excluded from selection (unless every candidate is disqualified, in
    which case the least-bad is returned and flagged).
    """
    pool = dict(candidates)
    if include_current and current_weights:
        pool["current"] = {"weights": dict(current_weights)}
    max_dd = float(profile.get("max_acceptable_drawdown", 0.35) or 0.35)
    min_cash = float(profile.get("min_cash_fraction", 0.0) or 0.0)

    scored = {}
    for name, data in pool.items():
        weights = data.get("weights") or {}
        if not weights:
            continue
        dd = assess_drawdown(weights, mu_central, {a: vol.get(a, 0.1) for a in weights}, horizon_years=horizon, inflation=inflation, investor_max_drawdown=max_dd, n_sims=800)
        # Objective fit: drawdown within tolerance, real return, cash floor.
        dd_ok = dd.get("median_within_tolerance")
        cash_ok = weights.get("cash", 0.0) + 1e-9 >= min_cash
        real_ret = sum(weights.get(a, 0.0) * mu_central.get(a, 0.0) for a in weights)
        real_ret = (1 + real_ret) / (1 + inflation) - 1
        objective_fit = (0.5 if dd_ok else 0.0) + 0.3 * _score_higher_better(real_ret, -0.02, 0.08) + (0.2 if cash_ok else 0.0)
        # Downside robustness: downside-scenario expected return + worst stress.
        down_ret = sum(weights.get(a, 0.0) * mu_down.get(a, 0.0) for a in weights)
        worst_stress = dd.get("worst_stress_return")
        downside = 0.6 * _score_higher_better(down_ret, -0.10, 0.05) + 0.4 * _score_higher_better(worst_stress if worst_stress is not None else -1.0, -0.5, 0.0)
        # Drawdown score: lower median drawdown is better; within tolerance bonus.
        med_dd = dd.get("median_max_drawdown") or dd.get("diagnostic_heuristic_drawdown") or max_dd
        drawdown_score = _score_lower_better(med_dd, 0.0, max_dd * 1.5)
        # Concentration: higher max weight / HHI -> worse.
        hhi = sum(w * w for w in weights.values())
        concentration = _score_lower_better(hhi, 0.1, 0.9)
        # Estimation robustness: penalise assets with high vol & illiquid; approximate by
        # vol-weighted dispersion (higher -> less robust).
        vol_dispersion = sum(weights.get(a, 0.0) * vol.get(a, 0.1) for a in weights)
        robustness = _score_lower_better(vol_dispersion, 0.02, 0.35)
        # Implementation cost/turnover vs current (if known).
        turnover = None
        if current_weights:
            turnover = 0.5 * sum(abs(weights.get(a, 0.0) - current_weights.get(a, 0.0)) for a in set(weights) | set(current_weights))
        cost_score = _score_lower_better(turnover if turnover is not None else 0.0, 0.0, 1.0)
        # Expected return (low weight).
        exp_ret_central = sum(weights.get(a, 0.0) * mu_central.get(a, 0.0) for a in weights)
        ret_score = _score_higher_better(exp_ret_central, 0.0, 0.09)
        components = {
            "objective_fit": round(objective_fit, 4),
            "downside_robustness": round(downside, 4),
            "drawdown": round(drawdown_score, 4),
            "estimation_robustness": round(robustness, 4),
            "concentration": round(concentration, 4),
            "implementation_cost": round(cost_score, 4),
            "expected_return": round(ret_score, 4),
        }
        total = sum(CRITERIA_WEIGHTS[k] * components[k] for k in CRITERIA_WEIGHTS)
        disqualified = []
        if dd_ok is False:
            disqualified.append(f"simulated median drawdown {med_dd:.1%} exceeds tolerated {max_dd:.1%}")
        if not cash_ok:
            disqualified.append(f"cash {weights.get('cash', 0.0):.1%} below required minimum {min_cash:.1%}")
        scored[name] = {
            "weights": {a: round(v, 6) for a, v in weights.items() if v > 1e-9},
            "score": round(total, 6),
            "component_scores": components,
            "drawdown": {
                k: dd.get(k) for k in ("median_max_drawdown", "severe_drawdown_p95", "frequency_exceeding_tolerance", "median_within_tolerance", "worst_stress_scenario", "worst_stress_return")
            },
            "real_return": round(real_ret, 6),
            "expected_return": round(exp_ret_central, 6),
            "turnover_vs_current": round(turnover, 6) if turnover is not None else None,
            "disqualified": disqualified,
            "eligible": not disqualified,
        }

    eligible = {name: row for name, row in scored.items() if row["eligible"]}
    ranking = sorted(scored.items(), key=lambda kv: (kv[1]["eligible"], kv[1]["score"]), reverse=True)
    if eligible:
        selected_name = max(eligible.items(), key=lambda kv: kv[1]["score"])[0]
        status = "selected"
    elif scored:
        selected_name = max(scored.items(), key=lambda kv: kv[1]["score"])[0]
        status = "least_bad_all_disqualified"
    else:
        selected_name = None
        status = "no_candidates"
    rationale = _rationale(selected_name, scored, ranking, current_weights)
    return {
        "selected": selected_name,
        "status": status,
        "selected_detail": scored.get(selected_name),
        "ranking": [
            {
                "candidate": name,
                "score": row["score"],
                "eligible": row["eligible"],
                "disqualified": row["disqualified"],
                "component_scores": row["component_scores"],
                "turnover_vs_current": row["turnover_vs_current"],
            }
            for name, row in ranking
        ],
        "criteria_weights": CRITERIA_WEIGHTS,
        "rationale": rationale,
        "current_included": "current" in scored,
        "forces_change": (selected_name not in (None, "current")) if current_weights else None,
        "note": (
            "Selection is a balanced multi-criteria comparison (objective fit, downside, drawdown, "
            "estimation robustness, concentration, implementation cost, with expected return lightly "
            "weighted). It is not a return/Sharpe maximiser; the current portfolio can be preferred and no "
            "change is forced. Disqualified candidates list the specific violation."
        ),
    }


def _rationale(selected_name, scored, ranking, current_weights) -> list[dict]:
    rationale = []
    selected = scored.get(selected_name)
    for name, row in ranking:
        if name == selected_name:
            accept = f"SELECTED: best balanced score {row['score']:.3f} among eligible candidates."
            if current_weights and name == "current":
                accept += " The unchanged current portfolio is preferred; no change recommended."
            rationale.append({"candidate": name, "decision": "accept", "reason": accept})
        elif not row["eligible"]:
            rationale.append({"candidate": name, "decision": "reject", "reason": "disqualified: " + "; ".join(row["disqualified"])})
        else:
            reason = f"eligible but lower balanced score {row['score']:.3f} than {selected_name}"
            if selected and row["component_scores"]["downside_robustness"] < selected["component_scores"]["downside_robustness"]:
                reason += " (weaker downside robustness)"
            if row.get("turnover_vs_current") is not None and row["turnover_vs_current"] > 0.15:
                reason += f" (higher turnover {row['turnover_vs_current']:.0%})"
            rationale.append({"candidate": name, "decision": "reject", "reason": reason})
    return rationale
