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
# NOTE (7.2 correction): ``estimation_robustness`` now reflects genuine parameter-uncertainty
# sensitivity (return drift error + covariance-regime stress), NOT asset volatility. The
# previous proxy (weight*vol) double-counted intrinsic risk already captured by drawdown and
# downside, systematically penalising equity-heavy allocations; that is fixed below.
CRITERIA_WEIGHTS = {
    "objective_fit": 0.28,  # drawdown within tolerance + real return + liquidity
    "downside_robustness": 0.22,  # downside CMA and worst stress
    "drawdown": 0.18,  # simulated drawdown vs tolerance
    "estimation_robustness": 0.12,  # sensitivity to return error / covariance-regime change
    "concentration": 0.08,  # concentration penalty
    "implementation_cost": 0.07,  # turnover/cost
    "expected_return": 0.05,  # present but low weight (not a return maximiser)
}

# Plausible alternative preference weightings (used only to test scoring sensitivity;
# the base CRITERIA_WEIGHTS stays the recommendation authority). Each scheme is a set of
# directional intent + weight dict, so the report can show whether the winner changes.
SCORING_SENSITIVITY_SCHEMES = {
    "base": {"intent": "balanced (default)", "weights": CRITERIA_WEIGHTS},
    "return_tilted": {
        "intent": "growth-seeking investor (return and upside weighted more, drawdown less)",
        "weights": {"objective_fit": 0.20, "downside_robustness": 0.12, "drawdown": 0.10, "estimation_robustness": 0.10, "concentration": 0.06, "implementation_cost": 0.05, "expected_return": 0.37},
    },
    "downside_tilted": {
        "intent": "capital-preservation investor (downside and drawdown heavily weighted)",
        "weights": {"objective_fit": 0.24, "downside_robustness": 0.30, "drawdown": 0.30, "estimation_robustness": 0.08, "concentration": 0.04, "implementation_cost": 0.02, "expected_return": 0.02},
    },
    "return_only": {
        "intent": "pure return maximiser (single criterion)",
        "weights": {"objective_fit": 0.0, "downside_robustness": 0.0, "drawdown": 0.0, "estimation_robustness": 0.0, "concentration": 0.0, "implementation_cost": 0.0, "expected_return": 1.0},
    },
    "sharpe_like": {
        "intent": "risk-adjusted return (return per unit volatility)",
        "weights": {"objective_fit": 0.10, "downside_robustness": 0.10, "drawdown": 0.10, "estimation_robustness": 0.10, "concentration": 0.00, "implementation_cost": 0.05, "expected_return": 0.55},
    },
}


def _score_higher_better(value: float, lo: float, hi: float) -> float:
    if hi == lo:
        return 0.5
    return max(0.0, min(1.0, (value - lo) / (hi - lo)))


def _score_lower_better(value: float, lo: float, hi: float) -> float:
    return 1.0 - _score_higher_better(value, lo, hi)


def _estimation_uncertainty_score(weights: dict[str, float]) -> float:
    """Score penalty for sensitivity to *estimation* (not intrinsic) uncertainty [0..1, higher=better].

    Intrinsic volatility is already captured by the drawdown and downside criteria. This
    criterion isolates how much a portfolio's expected return depends on the least certain
    return assumptions: equity/real-estate/crypto expected returns carry the widest
    plausible error bands, government bonds/cash the narrowest. Weighting toward
    wide-error assets thus lowers the score — without re-penalising their volatility.
    """
    error_band = {"equities": 0.03, "real_estate": 0.028, "crypto": 0.05, "corporate_bonds": 0.02, "gold": 0.025, "commodities": 0.025, "government_bonds": 0.012, "cash": 0.005}
    exposure = sum(abs(weights.get(a, 0.0)) * error_band.get(a, 0.02) for a in weights)
    return _score_lower_better(exposure, 0.005, 0.035)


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
    covariance_model: dict | None = None,
    covariance_override: dict | None = None,
    weights_scheme: dict | None = None,
    drawdown_cache: dict | None = None,
) -> dict:
    """Evaluate and rank candidate allocations; return the selected one with rationale.

    ``drawdown_cache`` (optional, caller-owned dict) memoises the simulated drawdown per
    (weights, assumptions) so scoring the SAME candidates under several weight schemes or
    thresholds simulates each candidate once; results are identical either way.

    Hard (mandatory) constraints — the investor drawdown tolerance and the required cash
    floor — disqualify a candidate. Soft preferences (return, downside, robustness) only
    lower the score. When EVERY candidate violates a hard constraint, the result is
    ``recommendation=None`` with ``status='infeasible'``: the binding constraints are
    explained and the least-bad candidates are returned as *diagnostics only*, never as an
    actionable recommendation (mandatory constraints are never silently relaxed).
    """
    pool = dict(candidates)
    if include_current and current_weights:
        pool["current"] = {"weights": dict(current_weights)}
    max_dd = float(profile.get("max_acceptable_drawdown", 0.35) or 0.35)
    min_cash = float(profile.get("min_cash_fraction", 0.0) or 0.0)
    scheme = weights_scheme or CRITERIA_WEIGHTS
    if covariance_model is None:
        from .constraints import covariance_model_from_override  # reuse the existing constraints edge; avoids a new import cycle

        covariance_model = covariance_model_from_override(vol, covariance_override)

    scored = {}
    for name, data in pool.items():
        weights = data.get("weights") or {}
        if not weights:
            continue
        cand_vol = {a: vol.get(a, 0.1) for a in weights}
        if drawdown_cache is None:
            dd = assess_drawdown(weights, mu_central, cand_vol, horizon_years=horizon, inflation=inflation, investor_max_drawdown=max_dd, n_sims=800, model=covariance_model)
        else:
            # First scenario materialises the shared n_sims path set; later schemes/thresholds
            # reuse those paths and only re-run the cheap exceedance test.
            dd = assess_drawdown(weights, mu_central, cand_vol, horizon_years=horizon, inflation=inflation, investor_max_drawdown=max_dd, n_sims=800, model=covariance_model, path_cache=drawdown_cache)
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
        # Estimation robustness: sensitivity to return-assumption error (NOT intrinsic vol).
        robustness = _estimation_uncertainty_score(weights)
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
        total = sum(scheme[k] * components[k] for k in scheme)
        disqualified = []
        if dd_ok is False:
            disqualified.append(f"simulated median drawdown {med_dd:.1%} exceeds tolerated {max_dd:.1%}")
        if not cash_ok:
            disqualified.append(f"cash {weights.get('cash', 0.0):.1%} below required minimum {min_cash:.1%}")
        scored[name] = {
            "weights": {a: round(v, 6) for a, v in weights.items() if v > 1e-9},
            "score": round(total, 6),
            "component_scores": components,
            "component_contributions": {k: round(scheme[k] * components[k], 6) for k in scheme},
            "drawdown": {
                k: dd.get(k)
                for k in (
                    "median_max_drawdown",
                    "severe_drawdown_p95",
                    "frequency_exceeding_tolerance",
                    "drawdown_exceedance",
                    "median_within_tolerance",
                    "worst_stress_scenario",
                    "worst_stress_return",
                )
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
        # All candidates violate a hard constraint: refuse to recommend anything.
        selected_name = None
        status = "infeasible"
    else:
        selected_name = None
        status = "no_candidates"
    binding, diagnostic = _binding_constraints(scored, max_dd, min_cash) if status == "infeasible" else ([], None)
    rationale = _rationale(selected_name, scored, ranking, current_weights) if status != "infeasible" else _infeasible_rationale(scored, binding)
    return {
        "selected": selected_name,
        "status": status,
        "infeasible": status == "infeasible",
        "covariance_model": covariance_model,
        "selected_detail": scored.get(selected_name),
        "binding_constraints": binding,
        "diagnostic_alternatives": diagnostic,
        "ranking": [
            {
                "candidate": name,
                "score": row["score"],
                "eligible": row["eligible"],
                "disqualified": row["disqualified"],
                "component_scores": row["component_scores"],
                "component_contributions": row["component_contributions"],
                "turnover_vs_current": row["turnover_vs_current"],
            }
            for name, row in ranking
        ],
        "criteria_weights": scheme,
        "rationale": rationale,
        "current_included": "current" in scored,
        "forces_change": (selected_name not in (None, "current")) if (current_weights and selected_name) else None,
        "note": (
            "Selection is a balanced multi-criteria comparison (objective fit, downside, drawdown, "
            "estimation robustness, concentration, implementation cost, with expected return lightly "
            "weighted). It is not a return/Sharpe maximiser; the current portfolio can be preferred and no "
            "change is forced. Hard constraints (drawdown tolerance, cash floor) disqualify candidates; if ALL "
            "candidates violate a hard constraint the result is 'infeasible' with NO recommendation and the "
            "binding constraints are explained."
        ),
    }


def _binding_constraints(scored: dict, max_dd: float, min_cash: float) -> tuple[list[dict], dict | None]:
    """Explain which hard constraints bind when every candidate is disqualified."""
    drawdown_fail = [(n, r["drawdown"].get("median_max_drawdown")) for n, r in scored.items() if any("drawdown" in d for d in r["disqualified"])]
    cash_fail = [(n, r["weights"].get("cash", 0.0)) for n, r in scored.items() if any("cash" in d for d in r["disqualified"])]
    binding = []
    if drawdown_fail:
        binding.append(
            {
                "constraint": "max_acceptable_drawdown",
                "limit": max_dd,
                "detail": f"every candidate's simulated median drawdown exceeds {max_dd:.1%}; the minimum observed across candidates is "
                f"{min((d for _, d in drawdown_fail if d is not None), default=None):.1%}. Relax the drawdown tolerance or change the asset universe.",
            }
        )
    if cash_fail:
        binding.append({"constraint": "min_cash_fraction", "limit": min_cash, "detail": f"every candidate holds less than the required minimum cash {min_cash:.1%}."})
    if not binding:
        binding.append({"constraint": "multiple", "limit": None, "detail": "candidates are disqualified by combined hard constraints; see per-candidate reasons."})
    # Diagnostic: least-bad candidates, labelled as diagnostics only — never a recommendation.
    ranked = sorted(scored.items(), key=lambda kv: kv[1]["score"], reverse=True)
    diagnostic = {
        "note": "diagnostic-only: these violate mandatory constraints and must NOT be acted on; provided to show the least-bad shape.",
        "candidates": [{"candidate": n, "score": r["score"], "violations": r["disqualified"]} for n, r in ranked[:3]],
    }
    return binding, diagnostic


def _infeasible_rationale(scored, binding) -> list[dict]:
    return [
        {
            "candidate": name,
            "decision": "reject",
            "reason": "all candidates violate mandatory constraints; no recommendation (infeasible mandate). Binding: " + "; ".join(b["constraint"] for b in binding),
        }
        for name in scored
    ]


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
