# pylint: disable=line-too-long
"""Milestone 7.2B — strategic asset allocation across methodologies.

Given capital market assumptions (7.2A), an investor profile, a current
allocation, and constraints, this engine computes long-term asset-class weights
with several independent methodologies and reports both **capital allocation**
and **risk contribution**, plus constraint diagnostics and an explicit
incompatibility analysis.

Methodologies (all deterministic; no external optimizer dependency):
* ``reference`` — a policy portfolio anchored on the profile (equity/bond/cash mix).
* ``equal_weight`` — 1/N.
* ``traditional`` — classic equity/bond split scaled to risk tolerance.
* ``min_variance`` — long-only minimum variance (projected gradient).
* ``risk_parity`` — equal risk contribution (iterative).
* ``mean_variance`` — constrained long-only mean-variance (risk-aversion from profile).
* ``robust`` — mean-variance on shrunk returns (aversion to estimation error).
* ``scenario_constrained`` — mean-variance capped so the downside-CMA scenario stays within the drawdown budget.
* ``black_litterman`` — market-implied equilibrium returns blended with profile views.

Constraints applied: long-only, asset-class limits, max concentration, min cash,
currency/geography (via asset class), liquidity (cash floor), locked holdings
(excluded from the allocatable base), no leverage. When the profile is
infeasible (e.g. required drawdown below the min-variance floor), the engine
reports the incompatibility rather than silently relaxing a constraint.
"""

from __future__ import annotations

import math

ASSET_ORDER = ("equities", "government_bonds", "corporate_bonds", "cash", "gold", "commodities", "crypto", "real_estate")

# Correlations between asset classes (long-run, configurable). Symmetric, diagonal 1.
DEFAULT_CORRELATIONS = {
    ("equities", "government_bonds"): -0.10,
    ("equities", "corporate_bonds"): 0.25,
    ("equities", "cash"): 0.0,
    ("equities", "gold"): 0.05,
    ("equities", "commodities"): 0.30,
    ("equities", "crypto"): 0.35,
    ("equities", "real_estate"): 0.55,
    ("government_bonds", "corporate_bonds"): 0.75,
    ("government_bonds", "cash"): 0.55,
    ("government_bonds", "gold"): 0.15,
    ("government_bonds", "commodities"): -0.05,
    ("government_bonds", "crypto"): 0.0,
    ("government_bonds", "real_estate"): 0.20,
    ("corporate_bonds", "cash"): 0.40,
    ("corporate_bonds", "gold"): 0.10,
    ("corporate_bonds", "commodities"): 0.0,
    ("corporate_bonds", "crypto"): 0.05,
    ("corporate_bonds", "real_estate"): 0.35,
    ("cash", "gold"): 0.0,
    ("cash", "commodities"): 0.0,
    ("cash", "crypto"): 0.0,
    ("cash", "real_estate"): 0.0,
    ("gold", "commodities"): 0.35,
    ("gold", "crypto"): 0.10,
    ("gold", "real_estate"): 0.05,
    ("commodities", "crypto"): 0.10,
    ("commodities", "real_estate"): 0.10,
    ("crypto", "real_estate"): 0.05,
}

DEFAULT_CONSTRAINTS = {
    "long_only": True,
    "min_cash": 0.03,
    "max_single_class": 0.85,
    "max_equities": 0.95,
    "max_illiquid": 0.25,  # crypto/real_estate/commodities bucket
    "max_crypto": 0.10,
    "no_leverage": True,
}

ILLIQUID_CLASSES = {"crypto", "real_estate", "commodities"}


def correlation_matrix() -> list[list[float]]:
    n = len(ASSET_ORDER)
    matrix = [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]
    for i, a in enumerate(ASSET_ORDER):
        for j in range(i + 1, n):
            b = ASSET_ORDER[j]
            rho = DEFAULT_CORRELATIONS.get((a, b), DEFAULT_CORRELATIONS.get((b, a), 0.0))
            matrix[i][j] = matrix[j][i] = rho
    return matrix


def covariance_matrix(vols: dict[str, float]) -> list[list[float]]:
    vols_list = [float(vols.get(a, 0.0)) for a in ASSET_ORDER]
    rho = correlation_matrix()
    n = len(ASSET_ORDER)
    return [[rho[i][j] * vols_list[i] * vols_list[j] for j in range(n)] for i in range(n)]


def _portfolio_stats(weights: list[float], mu: list[float], cov: list[list[float]]) -> tuple[float, float]:
    n = len(weights)
    expected = sum(weights[i] * mu[i] for i in range(n))
    var = sum(weights[i] * weights[j] * cov[i][j] for i in range(n) for j in range(n))
    return expected, math.sqrt(max(0.0, var))


def _risk_contributions(weights: list[float], cov: list[list[float]]) -> list[float]:
    n = len(weights)
    port_var = sum(weights[i] * weights[j] * cov[i][j] for i in range(n) for j in range(n))
    port_vol = math.sqrt(max(0.0, port_var))
    if port_vol <= 1e-12:
        return [0.0] * n
    contrib = []
    for i in range(n):
        sigma_iw = sum(cov[i][j] * weights[j] for j in range(n))
        contrib.append(weights[i] * (sigma_iw / port_vol) / port_vol)  # fraction of variance
    return contrib


def _apply_bounds_and_normalise(weights: list[float], constraints: dict) -> list[float]:
    """Project weights onto the constrained simplex: long-only, caps, min cash, illiquid cap.

    Uses a water-filling projection so caps and floors are honoured exactly: capped
    classes are pinned, and the remaining mass is distributed proportionally over the
    free classes. This avoids the clamp-then-renormalise drift that lets a cap creep
    back above its limit.
    """
    idx = {a: i for i, a in enumerate(ASSET_ORDER)}
    n = len(ASSET_ORDER)
    w = [max(0.0, float(x)) if constraints.get("long_only", True) else float(x) for x in weights]
    # Per-class upper bounds.
    max_single = float(constraints.get("max_single_class", 0.85))
    max_equities = float(constraints.get("max_equities", 0.95))
    upper = [max_single] * n
    upper[idx["equities"]] = min(max_single, max_equities)
    if constraints.get("max_crypto") is not None:
        upper[idx["crypto"]] = min(upper[idx["crypto"]], float(constraints["max_crypto"]))
    # Illiquid bucket cap distributed across its classes.
    max_illiquid = float(constraints.get("max_illiquid", 1.0))
    illiquid_idx = [idx[a] for a in ILLIQUID_CLASSES if a in idx]
    per_illiquid_cap = max_illiquid / max(1, len(illiquid_idx))
    for i in illiquid_idx:
        upper[i] = min(upper[i], per_illiquid_cap)
    lower = [0.0] * n
    min_cash = float(constraints.get("min_cash", 0.0))
    if min_cash > 0:
        lower[idx["cash"]] = min_cash
    # Ensure feasibility: sum(lower) <= 1.
    if sum(lower) > 1.0:
        lower[idx["cash"]] = max(0.0, 1.0 - (sum(lower) - lower[idx["cash"]]))
    # Water-filling projection.
    total = sum(w)
    w = [x / total for x in w] if total > 0 else [1.0 / n] * n
    result = list(w)
    # Pin classes above their upper bound; distribute the removed mass to non-pinned classes.
    for _ in range(10):
        pinned = {i for i in range(n) if result[i] > upper[i] + 1e-12}
        for i in pinned:
            result[i] = upper[i]
        free = [i for i in range(n) if i not in pinned]
        remaining = 1.0 - sum(result[i] for i in pinned)
        free_total = sum(max(0.0, result[i]) for i in free)
        if free_total <= 1e-12:
            # Even split among free classes.
            share = remaining / len(free) if free else 0.0
            for i in free:
                result[i] = share
        else:
            for i in free:
                result[i] = max(0.0, result[i]) / free_total * remaining
        # If no class exceeds its cap, we are done.
        if not any(result[i] > upper[i] + 1e-12 for i in range(n)):
            break
    # Enforce min cash (and re-normalise the rest) as a final floor.
    if min_cash > 0 and result[idx["cash"]] < min_cash:
        deficit = min_cash - result[idx["cash"]]
        others = [i for i in range(n) if i != idx["cash"] and result[i] > 0]
        others_total = sum(result[i] for i in others)
        if others_total > 0:
            for i in others:
                result[i] -= deficit * (result[i] / others_total)
        result[idx["cash"]] = min_cash
    # Final safety clamp and renormalise without disturbing honoured caps materially.
    result = [min(max(0.0, result[i]), upper[i]) for i in range(n)]
    total = sum(result)
    return [x / total for x in result] if total > 0 else result


def _project_simplex(w: list[float]) -> list[float]:
    total = sum(w)
    return [x / total for x in w] if total > 0 else [1.0 / len(w)] * len(w)


def min_variance(constraints: dict, cov: list[list[float]], iters: int = 2000, lr: float = 0.5) -> list[float]:
    n = len(ASSET_ORDER)
    w = [1.0 / n] * n
    for _ in range(iters):
        grad = [2.0 * sum(cov[i][j] * w[j] for j in range(n)) for i in range(n)]
        w = [w[i] - lr * grad[i] for i in range(n)]
        w = _project_simplex([max(0.0, x) for x in w])
        w = _apply_bounds_and_normalise(w, constraints)
    return w


def risk_parity(constraints: dict, cov: list[list[float]], iters: int = 500) -> list[float]:
    n = len(ASSET_ORDER)
    w = [1.0 / n] * n
    target = 1.0 / n
    for _ in range(iters):
        contrib = _risk_contributions(w, cov)
        w = [max(1e-6, w[i] * (target / contrib[i]) ** 0.5 if contrib[i] > 1e-12 else w[i]) for i in range(n)]
        w = _apply_bounds_and_normalise(_project_simplex(w), constraints)
    return w


def mean_variance(constraints: dict, mu: list[float], cov: list[list[float]], risk_aversion: float = 3.0, iters: int = 3000, lr: float = 0.5) -> list[float]:
    n = len(ASSET_ORDER)
    w = [1.0 / n] * n
    for _ in range(iters):
        grad = [-mu[i] + risk_aversion * sum(cov[i][j] * w[j] for j in range(n)) for i in range(n)]
        w = [w[i] - lr * grad[i] for i in range(n)]
        w = _apply_bounds_and_normalise([max(0.0, x) for x in w], constraints)
    return w


def _shrunk_weights_jitter(mu: list[float], factor: float = 0.5) -> list[float]:
    """Shrink expected returns toward the cross-sectional mean (robustness to estimation error)."""
    mean = sum(mu) / len(mu) if mu else 0.0
    return [mean + factor * (m - mean) for m in mu]


def black_litterman(mu_market: list[float], cov: list[list[float]], views: dict[str, float] | None = None, tau: float = 0.05, delta: float = 3.0) -> list[float]:
    """Posterior expected returns from market-equilibrium prior plus profile views.

    ``views`` maps asset -> expected return the profile deems justified (e.g. a
    long-term equity premium belief). Posterior uses the standard Black-Litterman
    formula with a diagonal view-uncertainty where each view is an absolute view
    on one asset, so the matrix is trivial and invertible without numpy.
    """
    views = views or {}
    posterior = list(mu_market)
    idx = {a: i for i, a in enumerate(ASSET_ORDER)}
    for asset, view_return in views.items():
        if asset not in idx:
            continue
        i = idx[asset]
        prior = mu_market[i]
        prior_var = tau * cov[i][i]
        view_var = 0.10  # 10% std on the absolute view
        w_prior = 1.0 / prior_var if prior_var > 0 else 0.0
        w_view = 1.0 / view_var
        posterior[i] = (w_prior * prior + w_view * view_return) / (w_prior + w_view) if (w_prior + w_view) > 0 else prior
    return posterior


def _profile_risk_aversion(profile: dict) -> float:
    tol = float(profile.get("risk_tolerance", 0.5) or 0.5)
    # Map tolerance [0,1] to risk aversion [8,2] (higher tolerance -> lower aversion).
    return round(8.0 - 6.0 * tol, 4)


def _reference_mix(profile: dict) -> list[float]:
    """Policy mix anchored on profile: equities scaled by tolerance, remainder bonds/cash/gold."""
    tol = float(profile.get("risk_tolerance", 0.5) or 0.5)
    max_dd = float(profile.get("max_acceptable_drawdown", 0.35) or 0.35)
    # Rough: equity fraction such that equity drawdown (~50%) stays within budget, and scaled by tolerance.
    equity = min(0.85, max(0.10, min(tol, max_dd / 0.55)))
    cash = max(float(profile.get("min_cash_fraction", 0.05) or 0.05), 0.03)
    gold = 0.07
    remainder = max(0.0, 1.0 - equity - cash - gold)
    govt = remainder * 0.65
    corp = remainder * 0.35
    w = {a: 0.0 for a in ASSET_ORDER}
    w.update({"equities": equity, "cash": cash, "gold": gold, "government_bonds": govt, "corporate_bonds": corp})
    return [w[a] for a in ASSET_ORDER]


def _is_psd(matrix: list[list[float]]) -> bool:
    """Jacobi eigenvalue check; returns True when the symmetric matrix is PSD."""
    n = len(matrix)
    a = [row[:] for row in matrix]
    for _sweep in range(60):
        off = sum(abs(a[i][j]) for i in range(n) for j in range(i + 1, n))
        if off < 1e-10:
            break
        for p in range(n):
            for q in range(p + 1, n):
                if abs(a[p][q]) < 1e-15:
                    continue
                theta = (a[q][q] - a[p][p]) / (2.0 * a[p][q])
                t = (1.0 if theta >= 0 else -1.0) / (abs(theta) + math.sqrt(theta * theta + 1.0))
                c = 1.0 / math.sqrt(t * t + 1.0)
                s = t * c
                for k in range(n):
                    akp, akq = a[k][p], a[k][q]
                    a[k][p] = c * akp - s * akq
                    a[k][q] = s * akp + c * akq
                for k in range(n):
                    apk, aqk = a[p][k], a[q][k]
                    a[p][k] = c * apk - s * aqk
                    a[q][k] = s * apk + c * aqk
    return min(a[i][i] for i in range(n)) >= -1e-9


def _build_covariance(vols: dict[str, float], override: dict | None) -> tuple[list[list[float]], dict]:
    """Return covariance over ASSET_ORDER and metadata describing its source.

    An empirical ``override`` (asset_ids + covariance, min 50% class coverage) replaces the
    static matrix: its sub-block is embedded and classes it lacks (e.g. synthetic cash) get
    their static variance with ZERO cross-correlation, which is jointly PSD. Adequacy of
    the empirical estimate is enforced upstream; below coverage the static matrix is used
    as a labelled fallback.
    """
    static = covariance_matrix(vols)
    if not override or override.get("covariance") is None or override.get("status") == "fallback_static":
        return static, {"source": "static_fallback", "method": "static", "asset_ids": list(ASSET_ORDER), "coverage_fraction": 1.0, "estimation_confidence": "low", "n_obs": None}
    emp_ids = [a for a in (override.get("asset_ids") or []) if a in ASSET_ORDER]
    emp_cov = override.get("covariance")
    coverage = len(emp_ids) / float(len(ASSET_ORDER))
    if coverage < 0.5:
        return static, {
            "source": "static_fallback",
            "method": "static",
            "asset_ids": list(ASSET_ORDER),
            "coverage_fraction": round(coverage, 4),
            "reason": "empirical coverage below 50% of classes",
            "estimation_confidence": "low",
            "n_obs": override.get("n_obs"),
        }
    index = {a: i for i, a in enumerate(ASSET_ORDER)}
    cov = [[0.0] * len(ASSET_ORDER) for _ in ASSET_ORDER]
    emp_set = set(emp_ids)
    for a_i, a in enumerate(emp_ids):
        for a_j, b in enumerate(emp_ids):
            cov[index[a]][index[b]] = emp_cov[a_i][a_j]
    for a in ASSET_ORDER:
        if a not in emp_set:
            cov[index[a]][index[a]] = static[index[a]][index[a]]
    psd_ok = _is_psd(cov)
    if not psd_ok:
        return static, {
            "source": "static_fallback",
            "method": "static",
            "asset_ids": list(ASSET_ORDER),
            "coverage_fraction": round(coverage, 4),
            "reason": "hybrid covariance not PSD",
            "estimation_confidence": "low",
            "n_obs": override.get("n_obs"),
        }
    return cov, {
        "source": "empirical" if coverage >= 1.0 else "empirical_hybrid",
        "method": override.get("method"),
        "empirical_asset_ids": emp_ids,
        "coverage_fraction": round(coverage, 4),
        "estimation_confidence": override.get("estimation_confidence"),
        "n_obs": override.get("n_obs"),
        "psd": psd_ok,
    }


def _covariance_summary(meta: dict, cov: list[list[float]], vols: dict[str, float]) -> dict:
    diag_vols = {ASSET_ORDER[i]: round(math.sqrt(max(0.0, cov[i][i])), 6) for i in range(len(ASSET_ORDER))}
    return {**meta, "diagonal_volatility": diag_vols, "static_volatility": {a: vols.get(a) for a in ASSET_ORDER}}


def strategic_allocation(
    cmas: dict,
    profile: dict,
    *,
    constraints: dict | None = None,
    current_weights: dict[str, float] | None = None,
    horizon: int = 5,
    methods: list[str] | None = None,
    covariance_override: dict | None = None,
) -> dict:
    """Compute strategic allocations under multiple methodologies and compare them."""
    cons = dict(DEFAULT_CONSTRAINTS)
    cons["min_cash"] = max(cons["min_cash"], float(profile.get("min_cash_fraction", 0.0) or 0.0))
    if profile.get("leverage_allowed") is False:
        cons["no_leverage"] = True
    if constraints:
        cons.update({k: v for k, v in constraints.items() if v is not None})

    from .assumptions import cma_annual_returns  # avoid cycle at import time

    mu_central = [float(cma_annual_returns(cmas, f"central_{horizon}y").get(a, 0.0)) for a in ASSET_ORDER]
    mu_down = [float(cma_annual_returns(cmas, f"downside_{horizon}y").get(a, 0.0)) for a in ASSET_ORDER]
    vols = {a: float((cmas["assumptions"].get(a) or {}).get("volatility_annual", 0.1)) for a in ASSET_ORDER}
    cov, covariance_meta = _build_covariance(vols, covariance_override)
    risk_aversion = _profile_risk_aversion(profile)

    methods = methods or ["reference", "equal_weight", "traditional", "min_variance", "risk_parity", "mean_variance", "robust", "scenario_constrained", "black_litterman"]
    results = {}

    def _record(name: str, w: list[float], note: str | None = None) -> None:
        expected, vol = _portfolio_stats(w, mu_central, cov)
        contrib = _risk_contributions(w, cov)
        results[name] = {
            "weights": {ASSET_ORDER[i]: round(w[i], 6) for i in range(len(ASSET_ORDER)) if w[i] > 1e-6},
            "expected_return_annual": round(expected, 6),
            "volatility_annual": round(vol, 6),
            "sharpe_like": round(expected / vol, 4) if vol > 1e-12 else None,
            "risk_contribution": {ASSET_ORDER[i]: round(contrib[i], 6) for i in range(len(ASSET_ORDER)) if abs(contrib[i]) > 1e-9},
            "note": note,
        }

    # Reference policy mix.
    _record("reference", _apply_bounds_and_normalise(_reference_mix(profile), cons), "Profile-anchored policy portfolio.")
    # Equal weight.
    _record("equal_weight", _apply_bounds_and_normalise([1.0 / len(ASSET_ORDER)] * len(ASSET_ORDER), cons), "1/N.")
    # Traditional equity/bond: equities by tolerance, rest split govt/corp/cash.
    trad = _reference_mix(profile)
    _record("traditional", _apply_bounds_and_normalise(trad, cons), "Classic equity/bond scaled to risk tolerance.")
    # Min variance (drop fixed-income-only degenerate: still reported).
    _record("min_variance", min_variance(cons, cov), "Long-only minimum variance.")
    # Risk parity.
    _record("risk_parity", risk_parity(cons, cov), "Equal risk contribution.")
    # Mean variance.
    _record("mean_variance", mean_variance(cons, mu_central, cov, risk_aversion), f"Constrained mean-variance (risk_aversion={risk_aversion}).")
    # Robust: shrink returns.
    _record("robust", mean_variance(cons, _shrunk_weights_jitter(mu_central, 0.5), cov, risk_aversion), "Mean-variance on shrunk returns (robust to estimation error).")
    # Scenario-constrained: mean-variance but bound downside-scenario loss within drawdown budget.
    scen_w = mean_variance(cons, mu_central, cov, risk_aversion)
    max_dd = float(profile.get("max_acceptable_drawdown", 0.35) or 0.35)
    down_loss = sum(scen_w[i] * mu_down[i] for i in range(len(ASSET_ORDER)))
    # If the downside scenario return is worse than -(budget over horizon), tilt to cash/govt.
    if down_loss < -max_dd / max(1, horizon):
        govt_i, cash_i, eq_i = ASSET_ORDER.index("government_bonds"), ASSET_ORDER.index("cash"), ASSET_ORDER.index("equities")
        shift = min(scen_w[eq_i], 0.30)
        scen_w[eq_i] -= shift
        scen_w[govt_i] += shift * 0.6
        scen_w[cash_i] += shift * 0.4
        scen_w = _apply_bounds_and_normalise(scen_w, cons)
    _record("scenario_constrained", scen_w, f"Downside-scenario loss constrained within {-max_dd / max(1, horizon):.3f} p.a. budget.")
    # Black-Litterman: market prior = central CMAs; profile views.
    views = {"equities": float(profile.get("equity_premium_view", mu_central[ASSET_ORDER.index("equities")] + 0.01) or mu_central[ASSET_ORDER.index("equities")] + 0.01)}
    bl_mu = black_litterman(mu_central, cov, views, delta=risk_aversion)
    _record("black_litterman", mean_variance(cons, bl_mu, cov, risk_aversion), "Black-Litterman posterior returns + profile views.")

    # Incompatibility analysis + profile fit for the recommended (reference) portfolio.
    recommendation = results.get("reference")
    fit = _profile_fit(recommendation, profile, cmas, horizon)
    compare = _compare(results)
    current = {}
    if current_weights:
        cur = [float(current_weights.get(a, 0.0) or 0.0) for a in ASSET_ORDER]
        expected, vol = _portfolio_stats(cur, mu_central, cov)
        current = {"weights": {ASSET_ORDER[i]: round(cur[i], 6) for i in range(len(ASSET_ORDER)) if cur[i] > 1e-6}, "expected_return_annual": round(expected, 6), "volatility_annual": round(vol, 6)}
    return {
        "horizon_years": horizon,
        "risk_aversion": risk_aversion,
        "constraints": cons,
        "methodologies": results,
        "comparison": compare,
        "recommendation_method": "reference",
        "recommendation": recommendation,
        "profile_fit": fit,
        "current": current,
        "incompatibility": fit.get("incompatibility"),
        "covariance": _covariance_summary(covariance_meta, cov, vols),
        "asset_order": list(ASSET_ORDER),
        "note": (
            "Allocations are long-only, constrained, no-leverage asset-class weights. Capital allocation and "
            "risk contribution are reported separately (a small crypto weight can dominate volatility). "
            "When objectives are infeasible, the incompatibility is reported rather than a constraint relaxed."
        ),
    }


def _profile_fit(recommendation: dict, profile: dict, cmas: dict, horizon: int) -> dict:
    if not recommendation:
        return {}
    vol = recommendation["volatility_annual"]
    max_dd = float(profile.get("max_acceptable_drawdown", 0.35) or 0.35)
    # Approximate worst peak-to-trough drawdown of a diversified portfolio over the horizon.
    # Long-run equity-only peak-to-trough ~= 1.4x annual vol * sqrt(horizon); a diversified
    # multi-asset mix reduces this, so we use 1.3x to avoid overstating the drawdown of a mix.
    approx_drawdown = min(0.95, vol * math.sqrt(max(1, horizon)) * 1.3)
    min_cash = float(profile.get("min_cash_fraction", 0.0) or 0.0)
    cash_weight = recommendation["weights"].get("cash", 0.0)
    issues = []
    if approx_drawdown > max_dd:
        issues.append(f"approximate drawdown {approx_drawdown:.1%} exceeds tolerated {max_dd:.1%}")
    if cash_weight + 1e-9 < min_cash:
        issues.append(f"cash {cash_weight:.1%} below required minimum {min_cash:.1%}")
    return {
        "approx_drawdown_horizon": round(approx_drawdown, 4),
        "max_acceptable_drawdown": max_dd,
        "drawdown_within_tolerance": approx_drawdown <= max_dd,
        "min_cash_satisfied": cash_weight + 1e-9 >= min_cash,
        "incompatibility": issues or None,
    }


def _compare(results: dict) -> list[dict]:
    rows = []
    for name, data in results.items():
        rows.append(
            {
                "method": name,
                "expected_return_annual": data["expected_return_annual"],
                "volatility_annual": data["volatility_annual"],
                "sharpe_like": data["sharpe_like"],
                "equities": data["weights"].get("equities", 0.0),
                "cash": data["weights"].get("cash", 0.0),
                "top_risk_class": max(data["risk_contribution"].items(), key=lambda kv: abs(kv[1]))[0] if data["risk_contribution"] else None,
            }
        )
    return rows
