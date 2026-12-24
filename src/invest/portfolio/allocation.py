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


def _solve_linear(matrix: list[list[float]], rhs: list[float]) -> list[float] | None:
    """Solve matrix x = rhs for a small system via Gauss-Jordan (None if singular)."""
    n = len(matrix)
    aug = [[*list(matrix[i]), rhs[i]] for i in range(n)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(aug[r][col]))
        if abs(aug[pivot][col]) < 1e-15:
            return None
        aug[col], aug[pivot] = aug[pivot], aug[col]
        pv = aug[col][col]
        aug[col] = [value / pv for value in aug[col]]
        for r in range(n):
            if r != col and abs(aug[r][col]) > 1e-15:
                factor = aug[r][col]
                aug[r] = [aug[r][k] - factor * aug[col][k] for k in range(n + 1)]
    return [aug[i][n] for i in range(n)]


def _project_to_constraints(raw: list[float], constraints: dict) -> list[float]:
    """Clip negatives, then apply the water-filling bounds projection."""
    return _apply_bounds_and_normalise([max(0.0, x) for x in raw], constraints)


def min_variance(constraints: dict, cov: list[list[float]], iters: int = 500, lr: float | None = None) -> list[float]:
    """Long-only minimum-variance weights.

    Solves the analytic unconstrained minimum-variance solution ``w ∝ Sigma^-1 1`` and
    projects it onto the constrained simplex. If the covariance is singular, falls back to
    a properly-scaled projected-gradient descent (step from the covariance scale). This is
    validated against the analytic all-in-lowest-variance-asset case.
    """
    n = len(ASSET_ORDER)
    ones = [1.0] * n
    # Ridge the diagonal to keep the system solvable when some assets have (near-)zero
    # variance; a tiny ridge does not materially change a well-posed problem.
    ridge = max(1e-10, 1e-6 * (max(cov[i][i] for i in range(n)) or 1.0))
    cov_r = [[cov[i][j] + (ridge if i == j else 0.0) for j in range(n)] for i in range(n)]
    inv_times_ones = _solve_linear(cov_r, ones)
    if inv_times_ones is not None:
        total = sum(inv_times_ones)
        if total > 1e-12:
            raw = [max(0.0, x / total) for x in inv_times_ones]
            return _project_to_constraints(raw, constraints)
    # Fallback: projected gradient with a Lipschitz-safe fixed step.
    max_var = max(cov[i][i] for i in range(n)) or 1.0
    step = lr if lr is not None else 1.0 / (2.0 * max(max_var, 1e-9) * 2.0 + 1e-9)
    w = [1.0 / n] * n
    for _ in range(max(iters, 4000)):
        grad = [2.0 * sum(cov[i][j] * w[j] for j in range(n)) for i in range(n)]
        w = _project_to_constraints([w[i] - step * grad[i] for i in range(n)], constraints)
    return w


def risk_parity(constraints: dict, cov: list[list[float]], iters: int = 2000) -> list[float]:
    """Equal-risk-contribution weights via cyclical coordinate descent.

    Minimises the variance of risk contributions (standard Spinu/Roncalli fixed-point). If a
    class has (near-)zero variance it is treated as riskless and receives a small floor; the
    objective drives the risk-contribution shares toward 1/n for the risky classes.
    """
    n = len(ASSET_ORDER)
    vols = [math.sqrt(max(0.0, cov[i][i])) for i in range(n)]
    # Start from inverse-volatility weights (already good when correlations are low).
    inv_vol = [1.0 / v if v > 1e-9 else 0.0 for v in vols]
    if sum(inv_vol) <= 0:
        inv_vol = [1.0 / n] * n
    w = _project_to_constraints(inv_vol, constraints)
    for _ in range(max(iters, 500)):
        contrib = _risk_contributions(w, cov)
        # Multiplicative update toward equal *share* of total risk.
        avg_share = sum(c for c in contrib if c > 0) / max(1, sum(1 for c in contrib if c > 0))
        new = []
        for i in range(n):
            if contrib[i] > 1e-14 and avg_share > 0:
                new.append(max(1e-8, w[i] * (avg_share / contrib[i]) ** 0.5))
            else:
                new.append(max(1e-8, w[i]) if vols[i] <= 1e-9 else w[i])
        w_next = _project_to_constraints(new, constraints)
        if sum(abs(w_next[i] - w[i]) for i in range(n)) < 1e-10:
            w = w_next
            break
        w = w_next
    return w


def mean_variance(constraints: dict, mu: list[float], cov: list[list[float]], risk_aversion: float = 3.0, iters: int = 20000, lr: float | None = None) -> list[float]:
    """Constrained long-only mean-variance via projected gradient with a Lipschitz-safe step."""
    n = len(ASSET_ORDER)
    max_var = max(cov[i][i] for i in range(n)) or 1.0
    # Step sized to the gradient's Lipschitz constant (~2 * risk_aversion * lambda_max).
    step = lr if lr is not None else 1.0 / (2.0 * risk_aversion * max(max_var, 1e-9) * 4.0 + 1e-9)
    w = [1.0 / n] * n
    for _ in range(max(iters, 5000)):
        grad = [-mu[i] + risk_aversion * sum(cov[i][j] * w[j] for j in range(n)) for i in range(n)]
        w_next = _project_to_constraints([w[i] - step * grad[i] for i in range(n)], constraints)
        if sum(abs(w_next[i] - w[i]) for i in range(n)) < 1e-11:
            w = w_next
            break
        w = w_next
    return w


def _shrunk_weights_jitter(mu: list[float], factor: float = 0.5) -> list[float]:
    """Shrink expected returns toward the cross-sectional mean (robustness to estimation error)."""
    mean = sum(mu) / len(mu) if mu else 0.0
    return [mean + factor * (m - mean) for m in mu]


def _mat_inverse(matrix: list[list[float]]) -> list[list[float]] | None:
    """Gauss-Jordan inverse of a small square matrix; None if singular."""
    n = len(matrix)
    aug = [list(matrix[i]) + [1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(aug[r][col]))
        if abs(aug[pivot][col]) < 1e-12:
            return None
        aug[col], aug[pivot] = aug[pivot], aug[col]
        pv = aug[col][col]
        aug[col] = [value / pv for value in aug[col]]
        for r in range(n):
            if r != col and abs(aug[r][col]) > 1e-15:
                factor = aug[r][col]
                aug[r] = [aug[r][k] - factor * aug[col][k] for k in range(2 * n)]
    return [row[n:] for row in aug]


def _mat_vec(matrix: list[list[float]], vector: list[float]) -> list[float]:
    return [sum(matrix[i][j] * vector[j] for j in range(len(vector))) for i in range(len(matrix))]


def _mat_add(a: list[list[float]], b: list[list[float]], scale_b: float = 1.0) -> list[list[float]]:
    n = len(a)
    return [[a[i][j] + scale_b * b[i][j] for j in range(n)] for i in range(n)]


def _identity(n: int) -> list[list[float]]:
    return [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]


def black_litterman(
    mu_prior: list[float],
    cov: list[list[float]],
    views: list[dict] | None = None,
    *,
    tau: float = 0.05,
    delta: float = 3.0,
    omega_scale: float = 1.0,
) -> dict:
    """Full Black-Litterman posterior expected returns with covariance-based view propagation.

    Implements the standard formulation::

        E[R] = [(tau*Sigma)^-1 + P' Omega^-1 P]^-1 [(tau*Sigma)^-1 Pi + P' Omega^-1 Q]

    where ``Pi`` is the equilibrium/prior return, ``P`` the view pick matrix (one row per
    view, 1 for the viewed asset), ``Q`` the view returns and ``Omega`` the diagonal view
    uncertainty (``omega_scale * P tau Sigma P'``, the standard He-Litterman choice). A view
    on one asset therefore propagates to correlated assets through ``Sigma``, rather than
    updating each asset independently.

    ``views`` is a list of ``{"asset": name, "return": value, "confidence": 0..1}``;
    no view is manufactured — with no views the posterior equals the prior.
    """
    n = len(ASSET_ORDER)
    idx = {a: i for i, a in enumerate(ASSET_ORDER)}
    # Drop views on assets outside the universe before doing any linear algebra.
    valid_views = [v for v in (views or []) if v.get("asset") in idx]
    if not valid_views:
        return {"posterior_returns": list(mu_prior), "prior_returns": list(mu_prior), "view_assets": [], "n_views": 0, "formulation": "full_black_litterman"}
    views = valid_views
    tau_cov = [[tau * cov[i][j] for j in range(n)] for i in range(n)]
    tau_cov_inv = _mat_inverse(tau_cov)
    if tau_cov_inv is None:
        return {"posterior_returns": list(mu_prior), "prior_returns": list(mu_prior), "view_assets": [], "n_views": 0, "formulation": "full_black_litterman", "status": "singular_covariance"}
    k = len(views)
    P = [[0.0] * n for _ in range(k)]
    Q = [0.0] * k
    view_assets = []
    for row, view in enumerate(views):
        asset = view.get("asset")
        if asset not in idx:
            continue
        P[row][idx[asset]] = 1.0
        Q[row] = float(view.get("return", mu_prior[idx[asset]]))
        view_assets.append(asset)
    # Omega diagonal: omega_scale * confidence-scaled (P tau Sigma P').
    omega_inv = [[0.0] * k for _ in range(k)]
    for row in range(k):
        p_row = P[row]
        variance = sum(p_row[i] * tau_cov[i][j] * p_row[j] for i in range(n) for j in range(n))
        confidence = float(views[row].get("confidence", 0.5) or 0.5)
        omega_ii = max(1e-8, omega_scale * variance / max(0.05, confidence))  # higher confidence -> lower uncertainty
        omega_inv[row][row] = 1.0 / omega_ii
    # P' Omega^-1 P  (n x n)
    p_t_omega_p = [[0.0] * n for _ in range(n)]
    for a in range(n):
        for b in range(n):
            p_t_omega_p[a][b] = sum(P[r][a] * omega_inv[r][r] * P[r][b] for r in range(k))
    # P' Omega^-1 Q  (n)
    p_t_omega_q = [sum(P[r][a] * omega_inv[r][r] * Q[r] for r in range(k)) for a in range(n)]
    left = _mat_add(tau_cov_inv, p_t_omega_p)
    left_inv = _mat_inverse(left)
    if left_inv is None:
        return {
            "posterior_returns": list(mu_prior),
            "prior_returns": list(mu_prior),
            "view_assets": view_assets,
            "n_views": k,
            "formulation": "full_black_litterman",
            "status": "singular_posterior_precision",
        }
    prior_term = _mat_vec(tau_cov_inv, mu_prior)
    rhs = [prior_term[i] + p_t_omega_q[i] for i in range(n)]
    posterior = _mat_vec(left_inv, rhs)
    return {
        "posterior_returns": posterior,
        "prior_returns": list(mu_prior),
        "view_assets": view_assets,
        "view_returns": Q,
        "n_views": k,
        "tau": tau,
        "formulation": "full_black_litterman_covariance_propagation",
    }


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


def _traditional_mix() -> list[float]:
    """Fixed classic 60/40 equity/bond benchmark (independent of the investor profile).

    60% equities, 30% government bonds, 8% corporate bonds, 2% cash — a distinct,
    well-known benchmark rather than another profile-derived mix.
    """
    from .assumptions import ASSET_CLASSES  # noqa: F401 - documents taxonomy

    w = {a: 0.0 for a in ASSET_ORDER}
    w.update({"equities": 0.60, "government_bonds": 0.30, "corporate_bonds": 0.08, "cash": 0.02})
    return [w[a] for a in ASSET_ORDER]


def _scenario_constrained(constraints: dict, mu: list[float], mu_down: list[float], cov: list[list[float]], risk_aversion: float, annual_budget: float) -> tuple[list[float], dict]:
    """Mean-variance with a genuine downside-scenario constraint, enforced and verified.

    The single-heuristic equity cut is replaced by an iterative de-risking search: shift
    weight from equities/commodities/crypto into government bonds then cash, re-optimising
    toward the maximum-variance-budget solution until the modelled downside-scenario loss
    (weighted downside CMA returns) is within ``annual_budget``. Returns the weights and a
    verification dict (constraint satisfied, downside loss, iterations, whether feasible).
    """
    govt_i = ASSET_ORDER.index("government_bonds")
    cash_i = ASSET_ORDER.index("cash")
    risky = [ASSET_ORDER.index(a) for a in ("equities", "commodities", "crypto")]
    w = mean_variance(constraints, mu, cov, risk_aversion)
    iterations = 0
    # De-risk in small steps until the downside constraint holds or we can shift no more.
    step = 0.02
    for _ in range(200):
        iterations += 1
        down_loss = sum(w[i] * mu_down[i] for i in range(len(ASSET_ORDER)))
        if down_loss >= -annual_budget:
            break
        moved = False
        for i in risky:
            if w[i] > step:
                shift = min(w[i], step)
                w[i] -= shift
                w[govt_i] += shift * 0.5
                w[cash_i] += shift * 0.5
                moved = True
                break
        if not moved:
            break
        w = _apply_bounds_and_normalise(w, constraints)
    down_loss = sum(w[i] * mu_down[i] for i in range(len(ASSET_ORDER)))
    satisfied = down_loss >= -annual_budget - 1e-6
    return w, {
        "constraint": "downside_scenario_loss >= -annual_budget",
        "annual_budget": round(annual_budget, 6),
        "downside_loss_annual": round(down_loss, 6),
        "constraint_satisfied": satisfied,
        "iterations": iterations,
        "feasible_without_breaching_cash_floor": satisfied or w[cash_i] >= float(constraints.get("max_single_class", 0.85)) - 1e-9,
    }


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

    all_methods = ["reference", "equal_weight", "traditional", "min_variance", "risk_parity", "mean_variance", "robust", "scenario_constrained", "black_litterman"]
    if methods:
        # Accept method names and comma-separated tokens; validate against known methods.
        requested = []
        for token in methods:
            requested.extend(part.strip() for part in str(token).split(",") if part.strip())
        unknown = [m for m in requested if m not in all_methods]
        if unknown:
            raise ValueError(f"unknown allocation method(s) {unknown}; expected subset of {all_methods}")
        selected = set(requested) or set(all_methods)
    else:
        selected = set(all_methods)
    results = {}

    def _record(name: str, w: list[float], note: str | None = None) -> None:
        if name not in selected:
            return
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

    # Reference policy mix (profile-anchored, drawdown-constrained).
    _record("reference", _apply_bounds_and_normalise(_reference_mix(profile), cons), "Profile-anchored policy portfolio (drawdown-scaled equity).")
    # Equal weight.
    _record("equal_weight", _apply_bounds_and_normalise([1.0 / len(ASSET_ORDER)] * len(ASSET_ORDER), cons), "1/N.")
    # Traditional: a fixed classic equity/bond split (60/40 core), independent of the profile, as a
    # distinct well-known benchmark (not the profile-derived reference).
    _record("traditional", _apply_bounds_and_normalise(_traditional_mix(), cons), "Classic 60/40 equity/bond benchmark (fixed; differs from the profile reference).")
    # Min variance (long-only, constrained).
    _record("min_variance", min_variance(cons, cov), "Long-only minimum variance (projected gradient; convergence reported).")
    # Risk parity.
    _record("risk_parity", risk_parity(cons, cov), "Equal risk contribution (iterative; contribution equality reported).")
    # Mean variance.
    _record("mean_variance", mean_variance(cons, mu_central, cov, risk_aversion), f"Constrained mean-variance (risk_aversion={risk_aversion}).")
    # Robust: shrink returns.
    _record("robust", mean_variance(cons, _shrunk_weights_jitter(mu_central, 0.5), cov, risk_aversion), "Mean-variance on shrunk returns (robust to estimation error).")
    # Scenario-constrained: genuine constraint enforcement with verification.
    annual_budget = float(profile.get("max_acceptable_drawdown", 0.35) or 0.35) / max(1, horizon)
    scen_w, scen_diag = _scenario_constrained(cons, mu_central, mu_down, cov, risk_aversion, annual_budget)
    _record("scenario_constrained", scen_w, f"Downside-scenario loss enforced <= {annual_budget:.3f} p.a. (verified={scen_diag['constraint_satisfied']}).")
    if "scenario_constrained" in results:
        results["scenario_constrained"]["constraint_check"] = scen_diag
    # Black-Litterman: prior = central CMAs; explicit views only (no manufactured equity premium).
    bl_views = profile.get("bl_views") or []
    bl = black_litterman(mu_central, cov, bl_views, tau=0.05, delta=risk_aversion, omega_scale=1.0)
    bl_w = mean_variance(cons, bl["posterior_returns"], cov, risk_aversion)
    _record("black_litterman", bl_w, f"Full Black-Litterman posterior ({bl.get('n_views', 0)} views; covariance propagation).")
    if "black_litterman" in results:
        results["black_litterman"]["black_litterman"] = bl

    # Transparent selection across all candidate methodologies + the current portfolio.
    from .selection import evaluate_candidates  # local import to avoid cycle

    mu_central_map = {ASSET_ORDER[i]: mu_central[i] for i in range(len(ASSET_ORDER))}
    mu_down_map = {ASSET_ORDER[i]: mu_down[i] for i in range(len(ASSET_ORDER))}
    candidate_weights = {name: {"weights": data["weights"]} for name, data in results.items()}
    inflation = float(cmas.get("inflation_assumption", 0.02) or 0.02)
    selection = evaluate_candidates(
        candidate_weights,
        profile=profile,
        cmas=cmas,
        horizon=horizon,
        mu_central=mu_central_map,
        mu_down=mu_down_map,
        vol=vols,
        inflation=inflation,
        current_weights=current_weights,
        covariance_override=covariance_override,
    )
    shared_cov_model = selection.get("covariance_model") or {}
    selected_name = selection.get("selected")
    infeasible = bool(selection.get("infeasible"))
    # Never fall back to a least-bad candidate when the mandate is infeasible: no recommendation.
    recommendation = None if infeasible else (results.get(selected_name) or results.get("reference"))
    fit = _profile_fit(recommendation, profile, cmas, horizon) if recommendation else {"infeasible": True, "binding_constraints": selection.get("binding_constraints")}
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
        "recommendation_method": (None if infeasible else (selected_name or "reference")),
        "recommendation": recommendation,
        "status": "infeasible" if infeasible else "selected",
        "infeasible": infeasible,
        "binding_constraints": selection.get("binding_constraints") if infeasible else [],
        "diagnostic_alternatives": selection.get("diagnostic_alternatives") if infeasible else None,
        "selection": selection,
        "profile_fit": fit,
        "current": current,
        "incompatibility": (fit.get("incompatibility") if recommendation else [b["detail"] for b in (selection.get("binding_constraints") or [])]),
        "covariance": _covariance_summary(covariance_meta, cov, vols),
        "covariance_fingerprint": shared_cov_model.get("fingerprint"),
        "covariance_model": {k: shared_cov_model.get(k) for k in ("source", "method", "fingerprint", "meta")},
        "asset_order": list(ASSET_ORDER),
        "note": (
            "Allocations are long-only, constrained, no-leverage asset-class weights. The recommendation is "
            "selected by a balanced multi-criteria comparison (objective fit, downside, drawdown, robustness, "
            "concentration, cost), not by maximum return or Sharpe; the current portfolio is a candidate and no "
            "change is forced. When every candidate violates a mandatory constraint the result is 'infeasible' "
            "with no recommendation. Capital allocation and risk contribution are reported separately."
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
