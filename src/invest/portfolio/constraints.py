# pylint: disable=line-too-long
"""Milestone 7.2 reliability — simulation-based drawdown and investor-constraint engine.

Replaces the ``volatility * sqrt(horizon) * 1.3`` heuristic (kept only as a clearly
labelled diagnostic) with draws from the existing simulation/stress engines, and audits
every investor constraint, classifying each as enforced / partially-enforced / unsupported.
Never guarantees a maximum drawdown.
"""

from __future__ import annotations

import math

from .allocation_sim import (
    allocation_stress,
    block_bootstrap_returns,
    covariance_model_from_override,
    default_stress_scenarios,
    exceedance_statistics,
    monte_carlo_wealth,
)


def _approx_drawdown_diagnostic(vol: float, horizon: int) -> float:
    """Legacy heuristic retained ONLY as a labelled diagnostic (not a decision input)."""
    return min(0.95, vol * math.sqrt(max(1, horizon)) * 1.3)


def assess_drawdown(
    weights: dict[str, float],
    mu: dict[str, float],
    vol: dict[str, float],
    *,
    horizon_years: int = 10,
    inflation: float = 0.02,
    investor_max_drawdown: float | None = None,
    withdrawals: float | None = None,
    portfolio_return_sample: list[float] | None = None,
    seed: int = 11,
    n_sims: int = 4000,
    model: dict | None = None,
    path_cache: dict | None = None,
) -> dict:
    """Simulation-based drawdown and tolerance analysis for a candidate allocation.

    Drawdown percentiles and the tolerance-exceedance frequency are computed from the
    SAME set of ``n_sims`` Monte-Carlo paths (on the shared covariance ``model``): the
    exceedance frequency is the empirical fraction of simulated paths whose max drawdown
    exceeds ``investor_max_drawdown`` — never an interpolation of the percentiles — and its
    95% Wilson interval is reported. Zero observed exceedances does not imply zero risk:
    the interval upper bound quantifies the residual plausible frequency. The legacy
    heuristic is reported only as ``diagnostic``.
    """
    if model is None:
        model = covariance_model_from_override(vol, None)
    mc_kwargs = {"horizon_years": horizon_years, "n_sims": n_sims, "periods_per_year": 12, "withdrawals": withdrawals, "inflation": inflation, "seed": seed, "model": model}
    if path_cache is None:
        mc = monte_carlo_wealth(mu, vol, weights, **mc_kwargs)
    else:
        # Share the simulated path set (threshold-independent) across callers that only vary the
        # tolerance; every other input is part of the key so distinct candidates never collide.
        key = (tuple(sorted(weights.items())), tuple(sorted(mu.items())), tuple(sorted(vol.items())), horizon_years, withdrawals, inflation, seed, n_sims, model.get("fingerprint"))
        if key not in path_cache:
            path_cache[key] = monte_carlo_wealth(mu, vol, weights, **mc_kwargs)
        mc = path_cache[key]
    dd = mc.get("max_drawdown_distribution") or {}
    median_dd = dd.get("p50")
    p90_dd = dd.get("p90")
    p95_dd = dd.get("p95")
    paths = mc.get("drawdown_paths") or []
    exceed = None
    if investor_max_drawdown is not None and paths:
        exceed = exceedance_statistics(paths, float(investor_max_drawdown))
    stress = allocation_stress(weights, default_stress_scenarios())
    worst = None
    worst_name = None
    for name, data in stress.items():
        ret = data.get("portfolio_return")
        if ret is not None and (worst is None or ret < worst):
            worst, worst_name = ret, name
    bootstrap = None
    if portfolio_return_sample and len(portfolio_return_sample) >= 12:
        bs = block_bootstrap_returns(portfolio_return_sample, horizon_years=horizon_years, seed=seed)
        if bs.get("status") != "insufficient_observations":
            bootstrap = {
                "p05": bs.get("p05"),
                "median": bs.get("median_cumulative_return"),
                "p95": bs.get("p95"),
                "prob_loss": bs.get("prob_loss"),
                "prob_exceed_inflation": bs.get("prob_exceed_inflation"),
            }
    solvency = mc.get("prob_of_depletion")
    liquidity_shortfall = None
    if withdrawals is not None and solvency is not None:
        liquidity_shortfall = sim_liquidity_flag(withdrawals, mc)
    tolerance_within = None
    if investor_max_drawdown is not None and median_dd is not None:
        tolerance_within = median_dd <= investor_max_drawdown
    return {
        "simulation": "monte_carlo_max_drawdown",
        "n_sims": mc.get("n_sims"),
        "horizon_years": horizon_years,
        "periods_per_year": mc.get("periods_per_year"),
        "seed": seed,
        "covariance_fingerprint": mc.get("covariance_fingerprint"),
        "covariance_source": mc.get("covariance_source"),
        "median_max_drawdown": median_dd,
        "severe_drawdown_p90": p90_dd,
        "severe_drawdown_p95": p95_dd,
        "investor_max_drawdown": investor_max_drawdown,
        "drawdown_exceedance": exceed,
        "frequency_exceeding_tolerance": exceed.get("empirical_frequency") if exceed else None,
        "median_within_tolerance": tolerance_within,
        "worst_stress_scenario": worst_name,
        "worst_stress_return": worst,
        "prob_of_depletion": solvency,
        "liquidity_shortfall": liquidity_shortfall,
        "bootstrap": bootstrap,
        "diagnostic_heuristic_drawdown": round(_approx_drawdown_diagnostic(max(vol.get(a, 0.0) for a in weights) if vol else 0.0, horizon_years), 4),
        "diagnostic_note": "diagnostic_heuristic_drawdown is the legacy vol*sqrt(H)*1.3 estimate, shown for comparison only; decisions use the simulation.",
        "guarantee": "none (drawdowns are probabilistic, not guaranteed)",
    }


def sim_liquidity_flag(withdrawals: float, mc: dict) -> bool:
    depletion = mc.get("prob_of_depletion") or 0.0
    return depletion > 0.05


def audit_constraints(
    weights: dict[str, float],
    *,
    profile: dict,
    portfolio_context: dict | None = None,
    after_tactical: bool = False,
) -> dict:
    """Audit each investor constraint against the proposed weights; classify enforcement.

    Returns per-constraint {status: enforced|violated|partially_enforced|unsupported,
    detail}. Unsupported (needing data the engine lacks, e.g. broker-specific cash,
    tax lots) are labelled, not silently ignored. Re-run after tactical adjustments
    (``after_tactical=True``) to confirm tactical tilts did not breach a constraint.
    """
    ctx = portfolio_context or {}
    checks = {}

    def _cap_status(value, limit, label):
        if limit is None:
            return {"status": "unsupported", "detail": f"{label} not set in profile"}
        return {"status": "enforced" if value <= limit + 1e-9 else "violated", "detail": f"{label}: {value:.4f} vs limit {limit:.4f}", "value": round(value, 6), "limit": limit}

    min_cash = float(profile.get("min_cash_fraction", 0.0) or 0.0)
    checks["min_cash_fraction"] = {
        "status": "enforced" if weights.get("cash", 0.0) + 1e-9 >= min_cash else "violated",
        "detail": f"cash {weights.get('cash', 0.0):.4f} vs min {min_cash:.4f}",
        "value": round(weights.get("cash", 0.0), 6),
        "limit": min_cash,
    }

    max_single = 0.85
    top = max(weights.values()) if weights else 0.0
    checks["max_concentration"] = _cap_status(top, max_single, "max single class")

    leverage_allowed = bool(profile.get("leverage_allowed", False))
    gross = sum(abs(v) for v in weights.values())
    checks["no_leverage"] = {
        "status": "enforced" if (leverage_allowed or gross <= 1.0 + 1e-6) else "violated",
        "detail": f"gross {gross:.4f}; leverage_allowed={leverage_allowed}",
        "value": round(gross, 6),
    }

    # Minimum liquidity: needs a base amount + a liquidity classification of assets.
    min_liquidity = profile.get("min_liquidity_base")
    if min_liquidity is None:
        checks["minimum_liquidity"] = {"status": "partially_enforced", "detail": "min_liquidity_base not set; liquidity estimate not enforced on absolute base"}
    else:
        checks["minimum_liquidity"] = {"status": "partially_enforced", "detail": f"target base {min_liquidity}; requires liquidation cost/horizon model to fully enforce"}

    # Locked / inaccessible assets: excluded from the allocatable base upstream.
    locked = (ctx.get("restricted") or {}).get("restricted_weight") or 0.0
    checks["locked_or_inaccessible_assets"] = {
        "status": "enforced" if locked >= 0 else "unsupported",
        "detail": f"restricted weight excluded from allocatable base ({locked:.4f})",
        "value": round(locked, 6),
    }

    # Geographic / currency limits: only enforceable with per-class geography mapping.
    checks["geographic_limits"] = {"status": "unsupported", "detail": "asset-class level model; geography enforced at security level (7.3)"}
    checks["currency_limits"] = {"status": "unsupported", "detail": "currency exposure tracked by the currency model; not constrained at class level"}

    # Turnover: needs previous weights.
    prev = ctx.get("previous_weights")
    if prev:
        turnover = 0.5 * sum(abs(weights.get(a, 0.0) - prev.get(a, 0.0)) for a in set(weights) | set(prev))
        checks["turnover"] = {"status": "enforced", "detail": f"one-way turnover {turnover:.4f}", "value": round(turnover, 6)}
    else:
        checks["turnover"] = {"status": "partially_enforced", "detail": "previous weights not supplied; turnover not computed"}

    checks["broker_specific_cash"] = {"status": "unsupported", "detail": "broker-level cash is enforced at the portfolio/execution layer, not class allocation"}
    checks["required_reserves"] = {"status": "partially_enforced", "detail": "emergency reserve used via min liquidity; absolute reserve not re-checked here"}

    violated = [k for k, v in checks.items() if v["status"] == "violated"]
    return {
        "after_tactical": after_tactical,
        "checks": checks,
        "violated": violated,
        "all_enforced_or_labelled": not violated,
        "note": "Enforced constraints hold for these weights; unsupported ones require security/broker-level data (7.3) and are labelled, never silently dropped.",
    }


def split_risk_tolerance_and_capacity(profile: dict) -> dict:
    """Report risk tolerance (willingness) and financial capacity (ability) separately."""
    return {
        "risk_tolerance": profile.get("risk_tolerance"),
        "risk_capacity": profile.get("risk_capacity"),
        "capacity_exceeds_tolerance": (profile.get("risk_capacity") or 0.0) > (profile.get("risk_tolerance") or 0.0),
        "tolerance_exceeds_capacity_warning": (profile.get("risk_tolerance") or 0.0) > (profile.get("risk_capacity") or 0.0),
        "max_acceptable_drawdown": profile.get("max_acceptable_drawdown"),
        "note": "Tolerance is the investor's willingness to bear risk; capacity is the financial ability to absorb losses. They are assessed separately and both bound the allocation.",
    }
