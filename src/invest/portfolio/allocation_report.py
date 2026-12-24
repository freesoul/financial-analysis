# ruff: noqa: E501
# pylint: disable=line-too-long
"""Milestone 7.2 reliability — comprehensive allocation report builder.

Assembles one report from every engine the audit requires (current portfolio,
economic environment, investor policy, acquired CMAs, strategic alternatives, the
selected strategic allocation, tactical adjustments, final proposed allocation, EUR
capital amounts, allocation bands, current-vs-proposed risk contributions, stress
comparison, Monte Carlo / block bootstrap, real & nominal returns, robustness,
no-action comparison, constraints, readiness/permissions and an evidence trail), and
renders it to Markdown and Excel. Output is written to the caller's path (gitignored
for real runs); private capital amounts only appear in that local artifact.
"""

from __future__ import annotations

import math

from .allocation import ASSET_ORDER, _portfolio_stats
from .allocation_sim import (
    allocation_stress,
    block_bootstrap_returns,
    covariance_model_from_override,
    default_stress_scenarios,
    exceedance_statistics,
    model_risk_contributions,
    model_tracking_error,
    monte_carlo_wealth,
    robustness_tests,
)
from .constraints import audit_constraints

ALLOCATION_BAND = 0.05  # recommended +/- band around each proposed weight
PER_100K = 100_000.0  # sanitised wealth projection base
COMPARISON_HORIZONS = (5, 10, 15, 20)
COMPARISON_SEED = 20261223  # fixed seed so candidates share identical random paths (CRN)


def _pct(value) -> str:
    try:
        return f"{float(value):.1%}"
    except (TypeError, ValueError):
        return "n/a"


def _eur(value) -> str:
    try:
        return f"{float(value):,.0f}"
    except (TypeError, ValueError):
        return "n/a"


def _simulate_report(*, mu_central, vols, model, tactical_weights, current_weights, horizon_years, inflation, max_dd, n_sims):
    """Run one Monte-Carlo path set on the proposed allocation (and the current one).

    The SAME per-path drawdowns feed the drawdown percentiles, the tolerance-exceedance
    frequency and (via a second identical call) the terminal-wealth summary, so results are
    reconciled by construction. Returns (mc_summary, drawdown_proposed, drawdown_current).
    """
    kw = {"horizon_years": horizon_years, "n_sims": n_sims, "periods_per_year": 12, "inflation": inflation, "model": model, "seed": COMPARISON_SEED}
    # One simulation supplies both the wealth summary and the per-path drawdowns.
    proposal = monte_carlo_wealth(mu_central, vols, tactical_weights, include_drawdown_paths=True, **kw)
    mc = {k: v for k, v in proposal.items() if k != "drawdown_paths"}
    paths = proposal["drawdown_paths"]
    dd_prop = drawdown_from_paths(paths, horizon_years=horizon_years, investor_max_drawdown=max_dd, weights=tactical_weights, model=model, seed=COMPARISON_SEED)
    dd_cur = None
    if current_weights:
        cur_paths = monte_carlo_wealth(mu_central, vols, current_weights, include_drawdown_paths=True, **kw)["drawdown_paths"]
        dd_cur = drawdown_from_paths(cur_paths, horizon_years=horizon_years, investor_max_drawdown=max_dd, weights=current_weights, model=model, seed=COMPARISON_SEED)
    return mc, dd_prop, dd_cur


def build_allocation_report(
    *,
    profile: dict,
    cmas: dict,
    strategic: dict,
    tactical: dict,
    current_classification: dict,
    portfolio_summary: dict,
    economic_environment: dict | None = None,
    readiness: dict | None = None,
    total_nav: float | None = None,
    portfolio_return_sample: list[float] | None = None,
    horizon_years: int = 5,
    covariance_override: dict | None = None,
) -> dict:
    """Build the full allocation report payload (structured; JSON-serialisable).

    All risk numbers (current/proposed volatility, risk contributions, tactical tracking
    error, Monte Carlo, drawdown, robustness) are computed from ONE shared covariance model
    (``covariance_model_from_override``) so they cannot silently disagree. One set of
    simulated paths (``n_sims`` Monte Carlo) produces the drawdown percentiles AND the
    tolerance-exceedance frequency AND the terminal-wealth percentiles — they are reconciled
    in ``11_drawdown.simulation_reconciliation``.
    """
    selected = strategic.get("recommendation") or {}
    strategic_weights = selected.get("weights") or {}
    tactical_weights = tactical.get("tactical_weights") or strategic_weights
    current_weights = current_classification.get("coarse_weights") or {}
    inflation = float(cmas.get("inflation_assumption", 0.02) or 0.02)
    vols = {a: float((cmas["assumptions"].get(a) or {}).get("volatility_annual", 0.1)) for a in ASSET_ORDER}
    mu_central = {a: float(((cmas["assumptions"].get(a) or {}).get("horizons", {}).get(horizon_years) or {}).get("nominal_annual_central", 0.0)) for a in ASSET_ORDER}
    mu_down = {a: float(((cmas["assumptions"].get(a) or {}).get("horizons", {}).get(horizon_years) or {}).get("nominal_annual_downside", 0.0)) for a in ASSET_ORDER}
    model = covariance_model_from_override(vols, covariance_override)
    cov = model["matrix"]
    max_dd = profile.get("max_acceptable_drawdown")

    def _moments(weights):
        w = [float(weights.get(a, 0.0)) for a in ASSET_ORDER]
        return _portfolio_stats(w, [mu_central[a] for a in ASSET_ORDER], cov), model_risk_contributions(weights, model)

    (cur_ret, cur_vol), cur_rc = _moments(current_weights)
    (prop_ret, prop_vol), prop_rc = _moments(tactical_weights)

    # Monte Carlo / bootstrap on the final proposed allocation — the shared path set.
    mc, drawdown_prop, drawdown_current = _simulate_report(
        mu_central=mu_central,
        vols=vols,
        model=model,
        tactical_weights=tactical_weights,
        current_weights=current_weights,
        horizon_years=horizon_years,
        inflation=inflation,
        max_dd=max_dd,
        n_sims=3000,
    )
    bootstrap = None
    if portfolio_return_sample and len(portfolio_return_sample) >= 12:
        bootstrap = block_bootstrap_returns(portfolio_return_sample, horizon_years=horizon_years)
    robustness = robustness_tests(mu_central, vols, tactical_weights)
    stress_proposed = allocation_stress(tactical_weights, default_stress_scenarios())
    stress_current = allocation_stress(current_weights, default_stress_scenarios()) if current_weights else {}

    # Ex-ante tactical tracking error under the SAME covariance model.
    tactical_te = model_tracking_error(tactical_weights, strategic_weights, model)

    # Candidate comparison harness (6 candidates) on consistent assumptions, CRN.
    comparison = compare_candidates(
        strategic=strategic,
        current_weights=current_weights,
        mu_central=mu_central,
        model=model,
        inflation=inflation,
        max_dd=float(max_dd or 0.35),
        horizons=COMPARISON_HORIZONS,
    )
    scoring_sensitivity = scoring_sensitivity_analysis(
        strategic=strategic,
        current_weights=current_weights,
        mu_central=mu_central,
        mu_down=mu_down,
        vol=vols,
        inflation=inflation,
        model=model,
        horizon=horizon_years,
        profile=profile,
    )

    # Capital amounts and bands.
    nav = float(total_nav) if total_nav is not None else None
    allocations = []
    for a in ASSET_ORDER:
        w = tactical_weights.get(a, 0.0)
        allocations.append(
            {
                "asset_class": a,
                "current_weight": round(current_weights.get(a, 0.0), 6),
                "strategic_weight": round(strategic_weights.get(a, 0.0), 6),
                "proposed_weight": round(w, 6),
                "band_low": round(max(0.0, w - ALLOCATION_BAND), 6),
                "band_high": round(min(1.0, w + ALLOCATION_BAND), 6),
                "capital_eur": round(w * nav, 2) if nav else None,
                "current_risk_contribution": round(cur_rc[ASSET_ORDER.index(a)], 6),
                "proposed_risk_contribution": round(prop_rc[ASSET_ORDER.index(a)], 6),
            }
        )

    no_action = {
        "current_return": round(cur_ret, 6),
        "current_vol": round(cur_vol, 6),
        "proposed_return": round(prop_ret, 6),
        "proposed_vol": round(prop_vol, 6),
        "current_real_return": round((1 + cur_ret) / (1 + inflation) - 1, 6),
        "proposed_real_return": round((1 + prop_ret) / (1 + inflation) - 1, 6),
        "delta_return": round(prop_ret - cur_ret, 6),
        "delta_vol": round(prop_vol - cur_vol, 6),
        "note": "No-action comparison uses the same CMAs and shared covariance model; it is not a trade recommendation.",
    }

    constraints = audit_constraints(
        tactical_weights, profile=profile, portfolio_context={"previous_weights": current_weights, "restricted": {"restricted_weight": current_classification.get("restricted_weight", 0.0)}}
    )
    selection = strategic.get("selection") or {}

    model_summary = {
        "source": model.get("source"),
        "method": model.get("method"),
        "fingerprint": model.get("fingerprint"),
        "asset_order": model.get("asset_order"),
        "observation_window": (model.get("meta") or {}).get("window"),
        "n_obs": (model.get("meta") or {}).get("n_obs"),
        "coverage_fraction": (model.get("meta") or {}).get("coverage_fraction"),
        "estimation_confidence": (model.get("meta") or {}).get("estimation_confidence"),
        "fallback_assumptions": (model.get("meta") or {}).get("artificial_diversification_note"),
        "artificial_diversification_classes": (model.get("meta") or {}).get("artificial_diversification_classes"),
        "diagonal_volatility": (model.get("meta") or {}).get("diagonal_volatility"),
    }

    report = {
        "milestone": "7.2",
        "as_of": cmas.get("as_of"),
        "base_currency": cmas.get("base_currency"),
        "horizon_years": horizon_years,
        "1_current_portfolio": {
            "weights": current_weights,
            "detailed": current_classification.get("detailed_weights"),
            "unresolved_weight": current_classification.get("unresolved_weight"),
            "portfolio": portfolio_summary,
        },
        "2_economic_environment": economic_environment or {},
        "3_investor_policy": profile,
        "4_capital_market_assumptions": {
            "current_market_informed": cmas.get("current_market_informed"),
            "data_quality": cmas.get("data_quality"),
            "reliability": (cmas.get("acquisition") or {}).get("reliability") if isinstance(cmas.get("acquisition"), dict) else None,
            "anchors": cmas.get("anchors"),
            "assumptions_summary": {a: (cmas.get("assumptions", {}).get(a, {}).get("horizons", {}).get(horizon_years)) for a in ASSET_ORDER},
        },
        "5_strategic_alternatives": strategic.get("comparison"),
        "6_selected_strategic": {
            "method": strategic.get("recommendation_method"),
            "status": strategic.get("status"),
            "infeasible": strategic.get("infeasible"),
            "binding_constraints": strategic.get("binding_constraints"),
            "weights": strategic_weights,
            "selection": selection,
        },
        "7_tactical_adjustments": {
            "adjustments": tactical.get("adjustments"),
            "tracking_error_idioms": tactical.get("tracking_error_vs_strategic"),
            "ex_ante_tracking_error": tactical_te,
            "dynamic_cash_reserve": tactical.get("dynamic_cash_reserve"),
            "signals_summary": tactical.get("signals"),
        },
        "8_proposed_allocation": allocations,
        "9_risk_contributions_current_vs_proposed": [{"asset_class": a, "current": round(cur_rc[ASSET_ORDER.index(a)], 6), "proposed": round(prop_rc[ASSET_ORDER.index(a)], 6)} for a in ASSET_ORDER],
        "10_returns": {
            "expected_nominal": round(prop_ret, 6),
            "expected_real": round((1 + prop_ret) / (1 + inflation) - 1, 6),
            "current_nominal": round(cur_ret, 6),
            "current_real": round((1 + cur_ret) / (1 + inflation) - 1, 6),
            "inflation": inflation,
        },
        "11_drawdown": drawdown_prop,
        "11b_drawdown_current": drawdown_current,
        "12_stress": {"proposed": stress_proposed, "current": stress_current},
        "13_monte_carlo": mc,
        "14_block_bootstrap": bootstrap,
        "15_robustness": robustness,
        "16_no_action_comparison": no_action,
        "17_constraints_and_limitations": {
            "constraints": constraints,
            "limitations": [
                "Asset-class level; individual-security optimization is 7.3.",
                "CMAs are anchored estimates with uncertainty, not forecasts.",
                "Empirical covariance depends on proxy history and can be short."
                + (
                    f" Classes without an empirical proxy use static variance with ZERO cross-correlation ({', '.join(model_summary['artificial_diversification_classes']) or 'none'}), which can overstate diversification."
                    if model_summary["artificial_diversification_classes"]
                    else ""
                ),
                "Drawdowns are probabilistic; no maximum drawdown is guaranteed. Zero observed exceedances is not zero risk (see 95% Wilson bound).",
                "Tactical signals depend on supplied conditions; neutral when evidence is weak.",
                "Geographic/currency/broker constraints are enforced at the security/execution layer (7.3).",
            ],
        },
        "18_readiness_and_permissions": readiness or {"note": "readiness not supplied"},
        "19_evidence_trail": {
            "cma_sources": (cmas.get("acquisition") or {}).get("inputs"),
            "covariance": model_summary,
            "covariance_fingerprint": model.get("fingerprint"),
            "cmas_method": cmas.get("method"),
        },
        "20_candidate_comparison": comparison,
        "21_scoring_sensitivity": scoring_sensitivity,
        "not_an_allocation_or_trade_recommendation": True,
    }
    return report


def drawdown_from_paths(
    drawdown_paths: list[float],
    *,
    horizon_years: int,
    investor_max_drawdown: float | None,
    weights: dict[str, float],
    model: dict,
    seed: int,
) -> dict:
    """Drawdown summary from a fixed per-path max-drawdown sample (percentiles + empirical exceedance)."""

    def _pctile(values, p):
        if not values:
            return None
        vals = sorted(values)
        rank = (len(vals) - 1) * p / 100.0
        lo, hi = math.floor(rank), math.ceil(rank)
        if lo == hi:
            return vals[lo]
        return vals[lo] * (1 - (rank - lo)) + vals[hi] * (rank - lo)

    exceed = exceedance_statistics(drawdown_paths, float(investor_max_drawdown)) if investor_max_drawdown is not None and drawdown_paths else None
    stress = allocation_stress(weights, default_stress_scenarios())
    worst_name, worst = None, None
    for name, data in stress.items():
        ret = data.get("portfolio_return")
        if ret is not None and (worst is None or ret < worst):
            worst, worst_name = ret, name
    return {
        "simulation": "monte_carlo_max_drawdown",
        "n_sims": len(drawdown_paths),
        "horizon_years": horizon_years,
        "periods_per_year": 12,
        "seed": seed,
        "covariance_fingerprint": model.get("fingerprint"),
        "covariance_source": model.get("source"),
        "median_max_drawdown": round(_pctile(drawdown_paths, 50), 6) if drawdown_paths else None,
        "severe_drawdown_p90": round(_pctile(drawdown_paths, 90), 6) if drawdown_paths else None,
        "severe_drawdown_p95": round(_pctile(drawdown_paths, 95), 6) if drawdown_paths else None,
        "investor_max_drawdown": investor_max_drawdown,
        "drawdown_exceedance": exceed,
        "frequency_exceeding_tolerance": exceed.get("empirical_frequency") if exceed else None,
        "median_within_tolerance": (round(_pctile(drawdown_paths, 50), 6) <= investor_max_drawdown) if (investor_max_drawdown is not None and drawdown_paths) else None,
        "worst_stress_scenario": worst_name,
        "worst_stress_return": worst,
        "guarantee": "none (drawdowns are probabilistic, not guaranteed; zero observed exceedances is not zero risk — see drawdown_exceedance.ci95_high)",
        "simulation_reconciliation": {
            "note": "Drawdown percentiles and the tolerance-exceedance frequency are computed from the SAME simulated path set (single Monte Carlo), not a separate smaller simulation.",
            "n_paths": len(drawdown_paths),
        },
    }


def _candidate_set(strategic: dict, current_weights: dict) -> dict:
    """Assemble the six candidate portfolios compared on consistent assumptions."""

    def _w(d):
        return {a: float((d or {}).get(a, 0.0)) for a in ASSET_ORDER}

    methods = strategic.get("methodologies") or {}
    rec_method = strategic.get("recommendation_method")
    chosen = (methods.get(rec_method) or {}).get("weights") or (strategic.get("recommendation") or {}).get("weights") or {}
    cands = {
        "current": _w(current_weights),
        "selected": _w(chosen),
        "reference": _w((methods.get("reference") or {}).get("weights")),
        "traditional_60_40": _w((methods.get("traditional") or {}).get("weights")),
        "growth_80_20": {a: 0.0 for a in ASSET_ORDER} | {"equities": 0.80, "government_bonds": 0.20},
        "risk_parity": _w((methods.get("risk_parity") or {}).get("weights")),
        "mean_variance": _w((methods.get("mean_variance") or {}).get("weights")),
    }
    return {k: v for k, v in cands.items() if sum(v.values()) > 0.0}


def terminal_multiplier_to_wealth(multiplier: float, principal: float = PER_100K) -> float:
    """Absolute real terminal wealth from a real terminal-wealth multiplier (1.0 == principal unchanged)."""
    return principal * float(multiplier)


def terminal_multiplier_to_gain(multiplier: float, principal: float = PER_100K) -> float:
    """Absolute real investment gain/loss from a real terminal-wealth multiplier."""
    return principal * (float(multiplier) - 1.0)


def geometric_annual_from_multiplier(multiplier: float, horizon_years: int) -> float:
    """Compound annual growth implied by a terminal multiplier over ``horizon_years``.

    Returns -1.0 (total loss) for a non-positive multiplier and 0.0 for h <= 0.
    """
    if horizon_years <= 0:
        return 0.0
    if multiplier <= 0.0:
        return -1.0
    return multiplier ** (1.0 / horizon_years) - 1.0


def _percentile(values: list[float], p: float) -> float:
    vals = sorted(values)
    if not vals:
        return 0.0
    rank = (len(vals) - 1) * p / 100.0
    lo, hi = math.floor(rank), math.ceil(rank)
    return vals[lo] if lo == hi else vals[lo] * (1 - (rank - lo)) + vals[hi] * (rank - lo)


def _terminal_stats(terminal_multipliers: list[float], horizon_years: int) -> dict:
    """Summarise simulated terminal wealth MULTIPLIERS (real; 1.0 == unchanged principal).

    Returns per-statistic terminal-wealth multipliers (real), cumulative investment
    returns (multiplier - 1) and simulated geometric annual returns (multiplier^(1/h) - 1),
    so downstream code never has to guess whether a number includes the initial principal.
    """

    def mult_stats(values):
        return {q: round(_percentile(values, q), 6) for q in (5, 25, 50, 75, 95)}

    mult = mult_stats(terminal_multipliers)
    cum = {q: round(mult[q] - 1.0, 6) for q in (5, 25, 50, 75, 95)}

    def _geo(m):
        return geometric_annual_from_multiplier(m, horizon_years)

    geo = {q: round(_geo(mult[q]), 6) for q in (5, 25, 50, 75, 95)}
    # Per-path geometric distribution (so its median is a true simulated compound return).
    per_path_geo = [_geo(m) for m in terminal_multipliers]
    return {
        "terminal_wealth_multiplier_real": mult,
        "cumulative_return_real": cum,
        "geometric_annual_return_real": geo,
        "per_path_geometric_annual_real": per_path_geo,
    }


def _recovery_estimate(weights: dict, mu_central: dict) -> dict:
    ret = max(1e-6, sum(weights.get(a, 0.0) * mu_central.get(a, 0.0) for a in weights))
    trough = 0.25
    years = math.log(1.0 / (1.0 - trough)) / math.log(1.0 + ret)
    return {
        "trough": trough,
        "expected_years_to_recover": round(years, 2),
        "expected_return": round(ret, 6),
        "note": "rough: expected-drift years to recover a representative 25% dip; not a guarantee.",
    }


def _stress_worst(weights: dict) -> dict:
    stress = allocation_stress(weights, default_stress_scenarios())
    worst_name, worst = None, None
    for name, data in stress.items():
        ret = data.get("portfolio_return")
        if ret is not None and (worst is None or ret < worst):
            worst, worst_name = ret, name
    return {"scenario": worst_name, "portfolio_return": worst}


def _turnover_cost(weights: dict, current: dict | None, bps: float = 30.0) -> dict:
    if not current:
        return {"turnover": None, "cost_bps": bps, "cost_fraction": None}
    turnover = 0.5 * sum(abs(float(weights.get(a, 0.0)) - float(current.get(a, 0.0))) for a in ASSET_ORDER)
    return {"turnover": round(turnover, 6), "cost_bps": bps, "cost_fraction": round(turnover * bps / 10000.0, 6)}


def compare_candidates(
    *,
    strategic: dict,
    current_weights: dict,
    mu_central: dict,
    model: dict,
    inflation: float,
    max_dd: float,
    horizons: tuple[int, ...] = COMPARISON_HORIZONS,
    seed: int = COMPARISON_SEED,
    n_paths: int = 3000,
) -> dict:
    """Compare candidate portfolios on consistent assumptions across horizons (CRN).

    Each candidate is simulated on the shared covariance model with the SAME random path
    block (common random numbers), so differences are attributable to weights, not noise.
    Wealth is per €100,000 of initial capital; opportunity cost is vs the growth 80/20 mix.
    """
    import random

    from .allocation_sim import _standard_normals, simulate_paths

    cands = _candidate_set(strategic, current_weights)
    results = {}
    for h in horizons:
        normals = _standard_normals(random.Random(seed + h), n_paths, h * 12, len(ASSET_ORDER))
        # Simulate every candidate (including growth) on the identical normals block.
        terminal_real = {}
        paths_by_name = {}
        by_weights: dict[tuple, dict] = {}
        for name, weights in cands.items():
            # Candidates with identical weights (e.g. the recommendation equals a methodology)
            # share one simulation on the shared normals block, so results are unchanged.
            wkey = tuple(round(float(weights.get(a, 0.0)), 12) for a in ASSET_ORDER)
            paths = by_weights.get(wkey)
            if paths is None:
                paths = simulate_paths(model, weights, mu_central, horizon_years=h, n_paths=n_paths, periods_per_year=12, normals=normals, active_assets=list(ASSET_ORDER), inflation=inflation, include_drawdown_series=False)
                by_weights[wkey] = paths
            terminal_real[name] = paths["terminal_real"]  # real terminal wealth MULTIPLIER (1.0 == unchanged)
            paths_by_name[name] = paths
        growth_mult = terminal_real.get("growth_80_20")
        growth_median_mult = round(_percentile(growth_mult, 50), 6) if growth_mult else None
        per_cand = {}
        for name, weights in cands.items():
            term = terminal_real[name]
            stats = _terminal_stats(term, h)
            mult = stats["terminal_wealth_multiplier_real"]
            prob_loss = sum(1 for m in term if m < 1.0) / len(term)
            exp_ret = sum(weights.get(a, 0.0) * mu_central.get(a, 0.0) for a in weights)
            dd_paths = paths_by_name[name]["drawdown_paths"]
            # Opportunity cost in equivalent terminal-wealth terms: candidate median real
            # WEALTH minus growth median real WEALTH, both as absolute per-€100k amounts.
            opp = None
            if growth_median_mult is not None:
                opp = round(terminal_multiplier_to_wealth(mult[50]) - terminal_multiplier_to_wealth(growth_median_mult), 2)
            per_cand[name] = {
                # Expected (arithmetic, from CMAs) annual returns — NOT simulated.
                "expected_arithmetic_nominal_annual": round(exp_ret, 6),
                "expected_arithmetic_real_annual": round((1 + exp_ret) / (1 + inflation) - 1, 6),
                # Simulated geometric (compound) annual return distribution.
                "simulated_geometric_annual_real": stats["geometric_annual_return_real"],
                "simulated_geometric_median_annual_real": round(_percentile(stats["per_path_geometric_annual_real"], 50), 6),
                # Real terminal wealth, unambiguous naming.
                "terminal_wealth_multiplier_real": mult,
                "cumulative_return_real": stats["cumulative_return_real"],
                "terminal_wealth_per_100k_real": {q: round(terminal_multiplier_to_wealth(mult[q]), 2) for q in (5, 25, 50, 75, 95)},
                "gain_loss_per_100k_real": {q: round(terminal_multiplier_to_gain(mult[q]), 2) for q in (5, 25, 50, 75, 95)},
                "prob_capital_loss_after_inflation": round(prob_loss, 6),
                "drawdown_exceedance": exceedance_statistics(dd_paths, max_dd) if max_dd is not None else None,
                "max_drawdown": {
                    "median": round(_percentile(dd_paths, 50), 6),
                    "p90": round(_percentile(dd_paths, 90), 6),
                    "p95": round(_percentile(dd_paths, 95), 6),
                },
                "recovery": _recovery_estimate(weights, mu_central),
                "severe_stress": _stress_worst(weights),
                "turnover_cost": _turnover_cost(weights, current_weights),
                "opportunity_cost_vs_growth_per_100k_real_median": opp,
            }
        results[f"{h}y"] = per_cand
    return {
        "horizons": list(horizons),
        "candidates": list(cands),
        "per_100k_initial": PER_100K,
        "common_random_numbers": True,
        "seed": seed,
        "covariance_fingerprint": model.get("fingerprint"),
        "units": "real (inflation-deflated); terminal_wealth_multiplier 1.0 == unchanged principal; _per_100k figures are absolute real amounts from a 100,000 initial principal.",
        "results": results,
        "note": "All candidates share identical random paths (CRN) and the same CMAs & covariance. Opportunity cost = candidate median real WEALTH minus 80/20 growth median real WEALTH, both absolute per €100,000 (negative = candidate ends behind growth). Expected arithmetic returns come from CMAs; simulated geometric returns come from the realised terminal-wealth distribution.",
    }


def scoring_sensitivity_analysis(
    *,
    strategic: dict,
    current_weights: dict,
    mu_central: dict,
    mu_down: dict,
    vol: dict,
    inflation: float,
    model: dict,
    horizon: int,
    profile: dict | None = None,
    include_unconstrained_diagnostic: bool = True,
) -> dict:
    """Re-rank candidates under plausible alternative preference weight schemes.

    Two families are reported:
    - ``policy_compliant``: the ACTUAL investor profile and all hard constraints are preserved
      (drawdown tolerance, cash floor); only the soft scoring weights vary. This is the
      decision-relevant sensitivity.
    - ``unconstrained_diagnostic``: hard gates relaxed (labelled diagnostic only); never a
      recommendation, used only to show how weights alone would rank with no mandate.

    The ``base`` scheme with the real profile reproduces the primary selection when the
    candidate set, inputs, paths, constraints and assumptions are identical.
    """
    from .selection import SCORING_SENSITIVITY_SCHEMES, evaluate_candidates

    real_profile = dict(profile) if profile else {"max_acceptable_drawdown": 1.0, "min_cash_fraction": 0.0}
    # Use the SAME candidate set as the primary selection (all methodologies + current) so the
    # base scheme reproduces the primary recommendation when inputs/constraints are identical.
    methodologies = strategic.get("methodologies") or {}
    pool = {name: {"weights": data.get("weights") or {}} for name, data in methodologies.items() if data.get("weights")}
    if not pool:  # fall back to the illustrative candidate set if methodologies are absent
        pool = {name: {"weights": w} for name, w in _candidate_set(strategic, current_weights).items() if name != "selected"}

    # One shared path cache: every scheme re-ranks the SAME candidates, so each candidate's
    # Monte-Carlo drawdown (threshold-independent) is simulated once rather than per scheme.
    drawdown_cache: dict = {}

    def _run(p, scheme_weights):
        res = evaluate_candidates(
            pool,
            profile=p,
            cmas={},
            horizon=horizon,
            mu_central=mu_central,
            mu_down=mu_down,
            vol=vol,
            inflation=inflation,
            current_weights=current_weights,
            include_current="current" not in pool,
            covariance_model=model,
            weights_scheme=scheme_weights,
            drawdown_cache=drawdown_cache,
        )
        return {"status": res.get("status"), "winner": res.get("selected"), "ranking": [(r["candidate"], r["score"], r["eligible"]) for r in res["ranking"][:5]]}

    compliant = {}
    diagnostic = {}
    for scheme_name, spec in SCORING_SENSITIVITY_SCHEMES.items():
        compliant[scheme_name] = {"intent": spec["intent"], **_run(real_profile, spec["weights"])}
        if include_unconstrained_diagnostic:
            diag_profile = {**real_profile, "max_acceptable_drawdown": 1.0, "min_cash_fraction": 0.0}
            diagnostic[scheme_name] = {"intent": spec["intent"], **_run(diag_profile, spec["weights"])}
    return {
        "profile_hard_constraints": {"max_acceptable_drawdown": real_profile.get("max_acceptable_drawdown"), "min_cash_fraction": real_profile.get("min_cash_fraction")},
        "policy_compliant": compliant,
        "unconstrained_diagnostic": diagnostic,
        "note": "policy_compliant preserves the investor profile and hard constraints and only varies soft weights; unconstrained_diagnostic relaxes hard gates and is a diagnostic only. The base scheme under the real profile should reproduce the primary selection.",
    }


def _render_comparison_section(report: dict) -> list[str]:
    """Render the candidate-comparison table and scoring-sensitivity rows."""
    out = []
    comp = report.get("20_candidate_comparison") or {}
    if comp:
        out.append(f"\n## 20. Candidate comparison (real, per 100,000 initial; CRN, covariance {comp.get('covariance_fingerprint')})")
        out.append(
            "| Candidate | Horizon | Exp. arith. nominal | Exp. arith. real | Sim. geom. median real | Median wealth | P5 | P25 | P75 | P95 | P(loss real) | Max DD med | Max DD p90 | Max DD p95 | DD exceed. | Recovery yrs | Worst stress | Turnover | Opp. cost vs growth |"
        )
        out.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|")
        for horizon_key in [f"{h}y" for h in COMPARISON_HORIZONS]:
            for name, row in (comp.get("results", {}).get(horizon_key) or {}).items():
                tw = row.get("terminal_wealth_per_100k_real") or {}
                dd = row.get("max_drawdown") or {}
                ex = row.get("drawdown_exceedance") or {}
                cost = row.get("turnover_cost") or {}
                stress = row.get("severe_stress") or {}
                out.append(
                    f"| {name} | {horizon_key} | {_pct(row.get('expected_arithmetic_nominal_annual'))} | {_pct(row.get('expected_arithmetic_real_annual'))} | {_pct(row.get('simulated_geometric_median_annual_real'))} | "
                    f"{_eur(tw.get(50))} | {_eur(tw.get(5))} | {_eur(tw.get(25))} | {_eur(tw.get(75))} | {_eur(tw.get(95))} | {_pct(row.get('prob_capital_loss_after_inflation'))} | "
                    f"{_pct(dd.get('median'))} | {_pct(dd.get('p90'))} | {_pct(dd.get('p95'))} | {_pct(ex.get('empirical_frequency'))} | {row.get('recovery', {}).get('expected_years_to_recover')} | {stress.get('scenario')} {_pct(stress.get('portfolio_return'))} | "
                    f"{_pct(cost.get('turnover'))} | {_eur(row.get('opportunity_cost_vs_growth_per_100k_real_median'))} |"
                )
    sens = report.get("21_scoring_sensitivity") or {}
    if sens:
        out.append("\n## 21. Scoring sensitivity")
        out.append(f"- Hard constraints preserved in policy-compliant sensitivity: {sens.get('profile_hard_constraints')}")
        for scheme, row in (sens.get("policy_compliant") or {}).items():
            out.append(f"  - [policy-compliant] {scheme} ({row.get('intent')}): winner **{row.get('winner')}** (status {row.get('status')}); top {[(c, s) for c, s, _ in row.get('ranking', [])[:3]]}")
        for scheme, row in (sens.get("unconstrained_diagnostic") or {}).items():
            out.append(f"  - [unconstrained DIAGNOSTIC only] {scheme}: weights-only winner {row.get('winner')}")
    return out


def render_allocation_markdown(report: dict) -> str:
    """Render the allocation report as readable Markdown."""
    lines = [f"# Portfolio allocation report (Milestone 7.2) — as of {report.get('as_of')} ({report.get('base_currency')}, horizon {report.get('horizon_years')}y)"]
    lines.append("\n> Not an allocation or trade recommendation. Read-only; no trading. Drawdowns are probabilistic.")
    cur = report["1_current_portfolio"]
    lines.append(f"\n## 1. Current portfolio\n- Unresolved/restricted weight (not allocated): {_pct(cur.get('unresolved_weight'))}")
    for a, w in (cur.get("weights") or {}).items():
        if w:
            lines.append(f"  - {a}: {_pct(w)}")
    env = report.get("2_economic_environment") or {}
    lines.append("\n## 2. Economic environment")
    if env.get("signals"):
        lines.append("- Tactical signal status (from M3 conditions): " + ", ".join(f"{k}={v}" for k, v in env["signals"].items()))
    summary = env.get("signal_summary") or {}
    if summary:
        lines.append(f"- Available: {summary.get('available_signals')}; active: {summary.get('active_signals')}; unavailable: {summary.get('unavailable_signals')}")
    for k, v in env.items():
        if isinstance(v, (str, int, float)) or v is None:
            lines.append(f"- {k}: {v}")
    pol = report["3_investor_policy"]
    lines.append(
        f"\n## 3. Investor policy\n- Horizon {pol.get('horizon_years')}y; risk tolerance {_pct(pol.get('risk_tolerance'))}, capacity {_pct(pol.get('risk_capacity'))}, max drawdown {_pct(pol.get('max_acceptable_drawdown'))}; min cash {_pct(pol.get('min_cash_fraction'))}."
    )
    cma = report["4_capital_market_assumptions"]
    lines.append(f"\n## 4. Capital market assumptions\n- Current-market-informed: **{cma.get('current_market_informed')}**; data quality: {cma.get('data_quality')}")
    rel = cma.get("reliability") or {}
    if rel:
        lines.append(f"- Reliability: {rel.get('summary')}")
        if rel.get("equity_valuation_observed") is False:
            lines.append(
                "- **Equity valuation has NOT been observed**: the equity earnings-yield anchor is a structural assumption, not a current market reading; equity-vs-bond attractiveness is therefore partially assumed."
            )
    lines.append("\n## 5. Strategic alternatives")
    for row in report.get("5_strategic_alternatives") or []:
        lines.append(f"- {row['method']}: ret {_pct(row['expected_return_annual'])}, vol {_pct(row['volatility_annual'])}, equities {_pct(row['equities'])}, cash {_pct(row['cash'])}")
    sel = report["6_selected_strategic"]
    if sel.get("infeasible"):
        lines.append(f"\n## 6. Selected strategic allocation\n- **INFEASIBLE — no recommendation.** Binding: {sel.get('binding_constraints')}")
    else:
        lines.append(f"\n## 6. Selected strategic allocation\n- Method: **{sel.get('method')}** (selection status {(sel.get('selection') or {}).get('status')})")
        for r in (sel.get("selection") or {}).get("rationale") or []:
            lines.append(f"  - {r['candidate']}: {r['decision']} — {r['reason']}")
    tac = report["7_tactical_adjustments"]
    te = tac.get("ex_ante_tracking_error") or {}
    lines.append(
        f"\n## 7. Tactical adjustments\n- Tracking error vs strategic (idioms/L1): {_pct(tac.get('tracking_error_idioms'))}; ex-ante TE under shared covariance: {_pct(te.get('tracking_error_annual'))}"
    )
    for adj in tac.get("adjustments") or []:
        lines.append(f"  - {adj['asset_class']} {adj['tilt']:+.2%} via {adj['signal']} — {adj['evidence']}")
    if not tac.get("adjustments"):
        lines.append("  - No tactical adjustments (neutral / insufficient evidence).")
    lines.append("\n## 8. Proposed allocation")
    lines.append("| Asset class | Current | Strategic | Proposed | Band | Capital |")
    lines.append("|---|---:|---:|---:|---|---:|")
    for row in report["8_proposed_allocation"]:
        cap = _eur(row.get("capital_eur")) if row.get("capital_eur") is not None else "n/a"
        lines.append(
            f"| {row['asset_class']} | {_pct(row['current_weight'])} | {_pct(row['strategic_weight'])} | {_pct(row['proposed_weight'])} | {_pct(row['band_low'])}-{_pct(row['band_high'])} | {cap} |"
        )
    lines.append("\n## 9. Risk contributions (current vs proposed)")
    for row in report["9_risk_contributions_current_vs_proposed"]:
        lines.append(f"- {row['asset_class']}: current {_pct(row['current'])}, proposed {_pct(row['proposed'])}")
    ret = report["10_returns"]
    lines.append(
        f"\n## 10. Expected returns\n- Proposed nominal {_pct(ret['expected_nominal'])}, real {_pct(ret['expected_real'])}; current nominal {_pct(ret['current_nominal'])}, real {_pct(ret['current_real'])} (inflation {_pct(ret['inflation'])})"
    )
    dd = report["11_drawdown"]
    ex = dd.get("drawdown_exceedance") or {}
    lines.append(
        f"\n## 11. Drawdown (simulated)\n- Median max drawdown {_pct(dd.get('median_max_drawdown'))}, p90 {_pct(dd.get('severe_drawdown_p90'))}, p95 {_pct(dd.get('severe_drawdown_p95'))}; "
        f"tolerance {_pct(dd.get('investor_max_drawdown'))}; exceedance {ex.get('n_exceedances')}/{ex.get('n_paths')} paths = {_pct(ex.get('empirical_frequency'))} "
        f"(95% CI {_pct(ex.get('ci95_low'))}-{_pct(ex.get('ci95_high'))}); worst stress {dd.get('worst_stress_scenario')} {_pct(dd.get('worst_stress_return'))}"
    )
    lines.append(f"- {dd.get('guarantee')}")
    lines.append(f"- Reconciliation: {(dd.get('simulation_reconciliation') or {}).get('note')} (n_paths={(dd.get('simulation_reconciliation') or {}).get('n_paths')})")
    lines.append("\n## 12. Stress (proposed vs current)")
    for name, data in (report["12_stress"].get("proposed") or {}).items():
        cur_ret = (report["12_stress"].get("current") or {}).get(name, {}).get("portfolio_return")
        lines.append(f"- {name}: proposed {_pct(data.get('portfolio_return'))}, current {_pct(cur_ret) if cur_ret is not None else 'n/a'}")
    mc = report["13_monte_carlo"]
    lines.append(
        f"\n## 13. Monte Carlo\n- Real terminal wealth median {mc.get('real_terminal_wealth', {}).get('median')}, p05 {mc.get('real_terminal_wealth', {}).get('p05')}, p95 {mc.get('real_terminal_wealth', {}).get('p95')}; depletion {mc.get('prob_of_depletion')}"
    )
    bs = report.get("14_block_bootstrap")
    lines.append(f"\n## 14. Block bootstrap\n- {('median ' + str(bs.get('median_cumulative_return')) + ', p05 ' + str(bs.get('p05'))) if bs else 'insufficient return history'}")
    rob = report["15_robustness"]
    lines.append(f"\n## 15. Robustness\n- Sensitivity: {rob.get('sensitivity')}")
    na = report["16_no_action_comparison"]
    lines.append(f"\n## 16. No-action comparison\n- Δ return {_pct(na['delta_return'])}, Δ vol {_pct(na['delta_vol'])} (proposed - current)")
    cl = report["17_constraints_and_limitations"]["constraints"]
    lines.append(f"\n## 17. Constraints and limitations\n- Violations: {cl['violated'] or 'none'}; all enforced/labelled: {cl['all_enforced_or_labelled']}")
    for lim in report["17_constraints_and_limitations"]["limitations"]:
        lines.append(f"  - {lim}")
    rd = report.get("18_readiness_and_permissions") or {}
    lines.append(f"\n## 18. Readiness and permissions\n- {rd.get('summary', rd)}")
    lines.append("\n## 19. Evidence trail")
    lines.append(f"- CMAs: {(report.get('19_evidence_trail') or {}).get('cmas_method')}")
    lines.append(f"- Covariance: {(report.get('19_evidence_trail') or {}).get('covariance')}")
    lines.extend(_render_comparison_section(report))
    return "\n".join(lines) + "\n"


def allocation_workbook_sheets(report: dict) -> list[dict]:
    """Return workbook sheet definitions for Excel export."""
    alloc_rows = [["Asset class", "Current", "Strategic", "Proposed", "Band low", "Band high", "Capital EUR", "Current risk", "Proposed risk"]]
    for row in report["8_proposed_allocation"]:
        alloc_rows.append(
            [
                row["asset_class"],
                row["current_weight"],
                row["strategic_weight"],
                row["proposed_weight"],
                row["band_low"],
                row["band_high"],
                row.get("capital_eur"),
                row["current_risk_contribution"],
                row["proposed_risk_contribution"],
            ]
        )
    stress_rows = [["Scenario", "Proposed", "Current"]]
    for name, data in (report["12_stress"].get("proposed") or {}).items():
        stress_rows.append([name, data.get("portfolio_return"), (report["12_stress"].get("current") or {}).get(name, {}).get("portfolio_return")])
    alt_rows = [["Method", "Expected return", "Volatility", "Equities", "Cash"]]
    for row in report.get("5_strategic_alternatives") or []:
        alt_rows.append([row["method"], row["expected_return_annual"], row["volatility_annual"], row["equities"], row["cash"]])
    return [
        {"name": "Allocation", "rows": alloc_rows},
        {"name": "Alternatives", "rows": alt_rows},
        {"name": "Stress", "rows": stress_rows},
    ]
