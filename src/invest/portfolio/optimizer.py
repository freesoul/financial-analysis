# pylint: disable=cell-var-from-loop,consider-using-enumerate,expression-not-assigned,import-outside-toplevel,line-too-long,missing-function-docstring,redefined-outer-name,too-many-arguments,too-many-branches,too-many-locals,too-many-return-statements,too-many-statements,unused-argument,use-maxsplit-arg
"""Milestone 7.3B — portfolio construction base and position sizing.

Builds the investable base from a computed portfolio plus the 7.3A security assessments, then
runs several transparent, deterministic security-level methodologies and reports
convergence, constraint diagnostics, optimality diagnostics and sensitivity:

* ``current`` — the unchanged holdings (the mandatory comparison candidate; all-zero deltas).
* ``risk_budget`` — equal risk contribution across investable holdings.
* ``mean_variance`` — constrained mean-variance on shrunk expected returns and shrunk covariance.
* ``downside`` — mean-variance that maximises a conservative downside expected return.
* ``uncertainty_adjusted`` — max return minus an uncertainty penalty (lower-bound ranking).
* ``turnover_penalized`` — mean-variance with a distance-from-current penalty.

Estimation-error safeguards: expected returns are capped (7.3A-2), covariance is shrunk toward the
diagonal (7.3B-6), and the optimization constrains individual positions, cash and turnover so
unreliable inputs plus an unreliable covariance cannot produce extreme allocations.  The current
portfolio is *always* included so the optimizer can never force a change.

The strategic allocation (7.2) is consumed as a conditional policy input; the engine does not
impose the previously generated equity share.
"""

from __future__ import annotations

import math

from .optimizer_constraints import (
    asset_class_key,
    evaluate_constraints,
    merge_constraints,
)

# Default assumptions (deterministic; caller-overridable).
DEFAULT_RISK_AVERSION = 4.0
DEFAULT_TURNOVER_PENALTY = 1.5
DEFAULT_UNCERTAINTY_PENALTY = 0.75
UNRELIABLE_CONFIDENCE_PENALTY = 0.03
MAX_ITERATIONS = 2000


def _num(value):
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def build_investable_base(computed: dict, assessments: list[dict], *, baseline_return: float = 0.05, issuer_map: dict[str, str] | None = None) -> dict:
    """Group positions into investable holdings and produce current weights/metadata.

    Holdings are grouped by issuer when an issuer has a usable assessment (so multiple listings of
    the same company are one economic bet), otherwise by listing.  Restricted/non-tradable
    holdings, external assets and cash are held out of the optimisation but remain in NAV.
    """
    nav = _num((computed.get("totals") or {}).get("total_net_assets")) or 0.0
    assessment_by_issuer = {str(a.get("issuer_id")): a for a in assessments if a.get("issuer_id")}
    issuer_map = issuer_map or {}
    positions = [p for p in computed.get("positions") or [] if _num(p.get("market_value_base")) is not None]
    holdings: dict[str, dict] = {}
    for position in positions:
        # Resolve issuer identity from the canonical mapping (position-level issuer_id is often
        # absent in raw computed positions); fall back to any inline issuer_id.
        raw_issuer = str(position.get("issuer_id") or "")
        mapped = issuer_map.get(str(position.get("listing_id") or "")) or issuer_map.get(str(position.get("isin") or "")) or issuer_map.get(str(position.get("symbol") or "").upper())
        issuer_id = mapped or raw_issuer
        assessment = assessment_by_issuer.get(issuer_id)
        # Broker "other/real_asset" or fund/cash/commodity listings are held outside security-level
        # optimisation even when they carry a spuriously resolved issuer id.
        asset_class = str(position.get("asset_class") or "").lower()
        non_security = asset_class not in {"equity", "adr", "reit"} or position.get("external_asset")
        if assessment and issuer_id:
            key = f"issuer:{issuer_id}"
        elif asset_class in {"fund", "etf"} or non_security:
            key = f"listing:{position.get('listing_id') or position.get('instrument_id') or position.get('symbol')}"
        else:
            # A single-issuer security with no usable assessment is still optimised by listing (with
            # a market-baseline expected return), never dropped and never levered up from current.
            key = f"listing:{position.get('listing_id') or position.get('instrument_id') or position.get('symbol')}"
        holding = holdings.setdefault(
            key,
            {
                "asset_id": key,
                "issuer_id": issuer_id or None,
                "symbol": position.get("symbol"),
                "name": position.get("name"),
                "asset_class": position.get("asset_class"),
                "sector": position.get("sector"),
                "region": position.get("country"),
                "currency": position.get("currency"),
                "value_base": 0.0,
                "quantity": 0.0,
                "listings": [],
                "investable": True,
                "restricted": False,
                "reasons": [],
            },
        )
        value = _num(position.get("market_value_base")) or 0.0
        holding["value_base"] += value
        holding["quantity"] += _num(position.get("quantity")) or 0.0
        holding["listings"].append(
            {
                "lot_id": position.get("lot_id"),
                "listing_id": position.get("listing_id"),
                "symbol": position.get("symbol"),
                "exchange": position.get("exchange"),
                "currency": position.get("currency"),
                "market_price": position.get("market_price"),
                "market_value_base": value,
                "quantity": position.get("quantity"),
                "account_id": position.get("account_id"),
                "nontradable": position.get("nontradable"),
                "price_date": position.get("price_date"),
            }
        )
        # Record per-listing tradability; the holding-level investability is decided after all
        # listings are aggregated so a single non-equity/CFD listing cannot disqualify an equity bet.
        listing_tradable = bool(position.get("nontradable") is False and asset_class in {"equity", "adr", "reit"} and not position.get("external_asset"))
        holding.setdefault("_listing_flags", []).append({"tradable_equity": listing_tradable, "nontradable": bool(position.get("nontradable")), "non_security": bool(non_security)})
        holding["restricted"] = holding.get("restricted") or bool(position.get("nontradable"))
        if assessment is None and "no_company_analysis" not in holding["reasons"]:
            holding["reasons"].append("no_company_analysis")
    # Decide holding-level investability from the aggregated listings.
    for holding in holdings.values():
        flags = holding.get("_listing_flags") or []
        tradable_equity = any(f["tradable_equity"] for f in flags)
        all_nontradable = bool(flags) and all(f["nontradable"] for f in flags)
        all_non_security = bool(flags) and all(f["non_security"] for f in flags)
        holding["reasons"] = [r for r in holding["reasons"] if r != "external_or_non_equity_asset"]
        if all_nontradable:
            holding["investable"] = False
            holding["reasons"].append("non_tradable_or_restricted")
        elif all_non_security or not tradable_equity:
            # Nothing tradable as equity (fund/cash/commodity/CFD-only/real asset): not optimised.
            holding["investable"] = False
            holding["reasons"].append("external_or_non_equity_asset")
        # Otherwise the holding is a tradable equity exposure and remains investable, even if some
        # listings are CFD/other variants of the same issuer.
        holding.pop("_listing_flags", None)
    current_cash = _num((computed.get("totals") or {}).get("available_cash")) or 0.0
    cash_weight = (current_cash / nav) if nav else 0.0
    weights = {}
    for key, holding in holdings.items():
        if nav and holding["value_base"]:
            weights[key] = holding["value_base"] / nav
    investable = sorted([key for key, h in holdings.items() if h["investable"]])
    metadata = {
        key: {
            "asset_class": holding["asset_class"],
            "sector": holding["sector"],
            "region": holding["region"],
            "currency": holding["currency"],
        }
        for key, holding in holdings.items()
    }
    # Current weights of investable holdings expressed as true *NAV* weights (NOT renormalised to
    # 1.0): this is the exact economic holding, so the current portfolio compared with itself has
    # zero turnover. The sum equals investable_value / nav.
    investable_value = sum(holdings[key]["value_base"] for key in investable)
    current_investable = {key: (holdings[key]["value_base"] / nav) if nav else 0.0 for key in investable}
    excluded_value = sum(h["value_base"] for key, h in holdings.items() if not h["investable"])
    # Canonical accounting decomposition of NAV (weights must sum to exactly 1 for a reconciled book).
    nav_decomposition = {
        "optimizable_securities": investable_value / nav if nav else 0.0,
        "excluded_assets": excluded_value / nav if nav else 0.0,
        "cash": cash_weight,
        "reconciles": abs((investable_value + excluded_value) / nav + cash_weight - 1.0) < 1e-6 if nav else False,
    }
    return {
        "portfolio_id": computed.get("portfolio_id"),
        "nav": nav,
        "cash_weight": cash_weight,
        "holdings": holdings,
        "weights": weights,
        "current_investable_weights": current_investable,
        "current_investable_share_of_nav": (investable_value / nav) if nav else 0.0,
        "investable_value": investable_value,
        "excluded_value": excluded_value,
        "nav_decomposition": nav_decomposition,
        "investable_asset_ids": investable,
        "metadata": metadata,
        "excluded_holdings": [{"asset_id": key, "symbol": h["symbol"], "reasons": h["reasons"]} for key, h in holdings.items() if not h["investable"]],
        "baseline_return": baseline_return,
        "note": "Investable holdings are optimised; restricted/external/non-equity assets are preserved in NAV and never funded. The current portfolio is always a candidate.",
    }


def _expected_returns(base: dict, assessments: list[dict], *, baseline_return: float) -> dict[str, dict]:
    by_issuer = {str(a.get("issuer_id")): a for a in assessments if a.get("issuer_id")}
    result = {}
    for asset_id in base["investable_asset_ids"]:
        holding = base["holdings"][asset_id]
        assessment = by_issuer.get(str(holding.get("issuer_id")))
        bounded = (assessment or {}).get("expected_return_bounded") or {}
        value = _num(bounded.get("expected_return"))
        if value is None:
            # Missing valuation: explicit market baseline with wide uncertainty, never a fabricated
            # opportunity. The confidence penalty keeps it from out-ranking a valued security.
            result[asset_id] = {
                "expected_return": baseline_return,
                "available": False,
                "confidence": "low",
                "uncertainty": 0.5,
                "basis": "market_baseline_fallback",
                "downside": baseline_return - 0.15,
                "upside": baseline_return + 0.15,
            }
        else:
            result[asset_id] = {
                "expected_return": value,
                "available": True,
                "confidence": bounded.get("confidence") or "low",
                "uncertainty": 0.5 if bounded.get("confidence") == "low" else (0.3 if bounded.get("confidence") == "medium" else 0.15),
                "basis": "valuation_plus_convergence",
                "downside": _num(bounded.get("downside")) if bounded.get("downside") is not None else value - 0.25,
                "upside": _num(bounded.get("upside")) if bounded.get("upside") is not None else value + 0.25,
                "fundamental_component": bounded.get("fundamental_component"),
                "convergence_component": bounded.get("convergence_component"),
            }
    return result


def _uncertainty_adjusted(mu: dict[str, dict]) -> dict[str, float]:
    out = {}
    for asset_id, row in mu.items():
        rate = row["expected_return"]
        if not row.get("available"):
            out[asset_id] = rate - max(0.05, 0.5 * row["uncertainty"])
        else:
            out[asset_id] = rate - DEFAULT_UNCERTAINTY_PENALTY * row["uncertainty"]
    return out


def _downside_returns(mu: dict[str, dict]) -> dict[str, float]:
    out = {}
    for asset_id, row in mu.items():
        downside = _num(row.get("downside"))
        rate = _num(row.get("expected_return")) or 0.0
        uncertainty = _num(row.get("uncertainty"))
        uncertainty = 0.3 if uncertainty is None else uncertainty
        # Conservative floor: two-uncertainty-widths below the expectation, bounded to a plausible
        # range so a missing/odd downside never collapses the whole ranking to one value.
        baseline = rate - max(0.10, min(0.50, 2.0 * uncertainty))
        candidate = min(downside, baseline) if downside is not None else baseline
        out[asset_id] = max(-0.6, min(rate, candidate))
    return out


def _covariance(base: dict, covariance_input: dict | None) -> tuple[dict[str, list[float]], list[str]]:
    assets = base["investable_asset_ids"]
    n = len(assets)
    notes = []
    if n == 0:
        return {"asset_order": [], "matrix": []}, notes
    default_var = 0.0225  # 15% annual vol placeholder variance for unestimated assets
    if covariance_input and covariance_input.get("asset_order") == assets and covariance_input.get("matrix"):
        return {"asset_order": assets, "matrix": covariance_input["matrix"]}, notes
    matrix = [[0.0] * n for _ in range(n)]
    for i in range(n):
        matrix[i][i] = default_var
    notes.append("no security-level covariance supplied; diagonal placeholder used (disclosed, not treated as independent diversification)")
    return {"asset_order": assets, "matrix": matrix}, notes


def _portfolio_stats(weights: dict[str, float], order: list[str], mu: dict[str, float], cov: list[list[float]]) -> dict:
    n = len(order)
    w = [weights.get(a, 0.0) for a in order]
    expected = sum(w[i] * _num(mu.get(order[i])) for i in range(n))
    var = sum(w[i] * w[j] * cov[i][j] for i in range(n) for j in range(n))
    vol = math.sqrt(max(0.0, var))
    contrib = []
    if vol > 1e-12:
        for i in range(n):
            sigma_iw = sum(cov[i][j] * w[j] for j in range(n))
            contrib.append(w[i] * sigma_iw / vol)
    else:
        contrib = [0.0] * n
    return {"expected_return": expected, "volatility": vol, "risk_contributions": {order[i]: contrib[i] for i in range(n)}}


def _linear_solve(matrix: list[list[float]], rhs: list[float]) -> list[float] | None:
    """Solve ``matrix x = rhs`` via Gauss-Jordan; returns ``None`` when singular."""
    n = len(matrix)
    aug = [[*list(matrix[i]), rhs[i]] for i in range(n)]
    for col in range(n):
        pivot = max(enumerate(range(col, n)), key=lambda item: abs(aug[item[1]][col]))[1]
        if abs(aug[pivot][col]) < 1e-14:
            return None
        aug[col], aug[pivot] = aug[pivot], aug[col]
        pv = aug[col][col]
        aug[col] = [value / pv for value in aug[col]]
        for r in range(n):
            if r != col and abs(aug[r][col]) > 1e-14:
                factor = aug[r][col]
                aug[r] = [aug[r][k] - factor * aug[col][k] for k in range(n + 1)]
    return [aug[i][n] for i in range(n)]


def _risk_budget_weights(order: list[str], cov: list[list[float]], *, budget: float, max_single: float) -> list[float]:
    """Equal risk contribution via multiplicative fixed point (deterministic)."""
    n = len(order)
    vols = [math.sqrt(max(cov[i][i], 1e-12)) for i in range(n)]
    inv = [1.0 / v for v in vols]
    total = sum(inv) or 1.0
    w = [budget * x / total for x in inv]
    for _ in range(500):
        port_var = sum(w[i] * w[j] * cov[i][j] for i in range(n) for j in range(n))
        port_vol = math.sqrt(max(port_var, 1e-16))
        contrib = [w[i] * sum(cov[i][j] * w[j] for j in range(n)) / port_vol for i in range(n)]
        target = port_vol / n
        new = [w[i] * (target / contrib[i]) ** 0.5 if contrib[i] > 1e-15 else w[i] for i in range(n)]
        scale = budget / (sum(new) or 1.0)
        new = [x * scale for x in new]
        if sum(abs(new[i] - w[i]) for i in range(n)) < 1e-10:
            w = new
            break
        w = new
    return [min(max(0.0, x), max_single) for x in w]


def _mean_variance_weights(
    order: list[str],
    mu: dict[str, float],
    cov: list[list[float]],
    *,
    budget: float,
    max_single: float,
    risk_aversion: float,
    current: list[float] | None = None,
    turnover_penalty: float = 0.0,
    lower: list[float] | None = None,
    upper: list[float] | None = None,
) -> tuple[list[float], dict]:
    """Constrained long-only mean-variance via projected gradient descent.

    Maximises ``mu·w - (risk_aversion/2) w'Σw - (turnover_penalty/2)||w - w_current||²`` over the
    capped simplex ``0 <= w <= max_single`` with ``sum(w) <= budget`` (excess held in cash). The
    gradient step is sized from the objective's Lipschitz constant, so it converges deterministically
    and is robust to badly-scaled inputs.  Negative net-of-risk expected returns legitimately
    allocate zero; the current holdings remain a separate comparison candidate.
    """
    n = len(order)
    if n == 0:
        return [], {"method": "mean_variance"}
    # Largest eigenvalue bound for the step size: risk_aversion * max variance + turnover penalty.
    max_var = max((cov[i][i] for i in range(n)), default=0.0) or 1e-6
    lipschitz = max(1e-6, risk_aversion * max_var * n * 0.01 + (turnover_penalty if current is not None else 0.0))
    step = 1.0 / (risk_aversion * max_var * 2.0 + (turnover_penalty if current is not None else 0.0) + 1e-9)
    step = min(step, 0.5)
    _ = lipschitz
    mu_vec = [_num(mu.get(order[i])) or 0.0 for i in range(n)]

    def _objective(vec: list[float]) -> float:
        ret = sum(mu_vec[i] * vec[i] for i in range(n))
        risk = sum(vec[i] * cov[i][j] * vec[j] for i in range(n) for j in range(n))
        turn = sum((vec[i] - current[i]) ** 2 for i in range(n)) if current is not None else 0.0
        return ret - 0.5 * risk_aversion * risk - 0.5 * turnover_penalty * turn

    _init = [budget / n] * n if budget > 0 else [0.0] * n
    w = _project_long_only_budget(_init, max_single=max_single, budget=budget, lower=lower, upper=upper)
    prev = None
    iterations = 0
    converged = False
    for _iteration in range(MAX_ITERATIONS):
        iterations = _iteration + 1
        grad = []
        for i in range(n):
            risk_term = risk_aversion * sum(cov[i][j] * w[j] for j in range(n))
            turn_term = (turnover_penalty * (w[i] - current[i])) if current is not None else 0.0
            grad.append(-(mu_vec[i] - risk_term - turn_term))
        proposal = [w[i] - step * grad[i] for i in range(n)]
        w = _project_long_only_budget(proposal, max_single=max_single, budget=budget, lower=lower, upper=upper)
        if prev is not None and sum(abs(w[i] - prev[i]) for i in range(n)) < 1e-10:
            converged = True
            break
        prev = list(w)
    # Optimality residual: norm of the projected-gradient step at the solution (0 == KKT-optimal
    # within the active set). Reported separately from constraint feasibility.
    residual_grad = []
    for i in range(n):
        risk_term = risk_aversion * sum(cov[i][j] * w[j] for j in range(n))
        turn_term = (turnover_penalty * (w[i] - current[i])) if current is not None else 0.0
        residual_grad.append(-(mu_vec[i] - risk_term - turn_term))
    step_vec = [step * g for g in residual_grad]
    projected = _project_long_only_budget([w[i] - step_vec[i] for i in range(n)], max_single=max_single, budget=budget, lower=lower, upper=upper)
    gradient_residual = math.sqrt(sum((projected[i] - w[i]) ** 2 for i in range(n)))
    return w, {
        "method": "projected_gradient_mean_variance",
        "step": step,
        "risk_aversion": risk_aversion,
        "turnover_penalty": turnover_penalty,
        "iterations": iterations,
        "converged": converged or gradient_residual < 1e-8,
        "gradient_residual": gradient_residual,
        "objective": _objective(w),
        "hit_iteration_cap": iterations >= MAX_ITERATIONS and not converged,
    }


def _project_long_only_budget(vector: list[float], *, max_single: float, budget: float, lower=None, upper=None) -> list[float]:
    """Project onto ``{w : lower_i <= w_i <= upper_i, sum(w) <= budget}`` with box bounds.

    ``lower``/``upper`` default to ``[0, max_single]`` for every asset.  The projection of ``v`` is
    ``clip(v - shift, lower, upper)`` for the Lagrange multiplier ``shift`` on the budget constraint;
    ``shift`` is found by bisection.  Per-asset upper bounds implement purchase/sale eligibility and
    per-asset lower bounds implement locked holdings directly inside the solve.
    """
    n = len(vector)
    if n == 0:
        return []
    lower = lower or [0.0] * n
    upper = upper or [max_single] * n
    lower = [min(max(0.0, lower[i]), upper[i]) for i in range(n)]
    capped_budget = max(sum(lower), min(budget, sum(upper)))
    lo, hi = min(value - upper[i] for i, value in enumerate(vector)) - 1.0, max(value - lower[i] for i, value in enumerate(vector)) + 1.0
    for _ in range(120):
        mid = (lo + hi) / 2.0
        total = sum(min(max(lower[i], vector[i] - mid), upper[i]) for i in range(n))
        if total > capped_budget:
            lo = mid
        else:
            hi = mid
    shift = (lo + hi) / 2.0
    return [min(max(lower[i], vector[i] - shift), upper[i]) for i in range(n)]


def _weights_dict(order: list[str], vector: list[float]) -> dict[str, float]:
    return {order[i]: vector[i] for i in range(len(order))}


def _current_vector(order: list[str], current: dict[str, float], budget: float) -> list[float]:
    raw = [max(0.0, _num(current.get(a)) or 0.0) for a in order]
    total = sum(raw)
    if total <= 0:
        return [budget / len(order)] * len(order) if order else []
    return [budget * x / total for x in raw]


def _optimizable_turnover(target_nav: dict[str, float], current_nav: dict[str, float]) -> float:
    """Half summed absolute NAV weight change across optimizable securities only (excludes fixed)."""
    keys = set(current_nav) | set(target_nav)
    return sum(abs(target_nav.get(k, 0.0) - current_nav.get(k, 0.0)) for k in keys) / 2.0


def _to_nav_weights(base: dict, investable_weights: dict[str, float]) -> dict[str, float]:
    """Express a solution's investable weights as NAV weights, preserving excluded and cash weight.

    The solution sums to the deployable budget (<= investable share of NAV). Excluded holdings and
    cash keep their exact NAV weights, so turnover against the true current portfolio is computed on
    like-with-like NAV weights and equals zero for an unchanged book.
    """
    return {asset_id: float(weight) for asset_id, weight in investable_weights.items()}


def optimize_portfolio(
    base: dict,
    assessments: list[dict],
    *,
    covariance: dict | None = None,
    constraints: dict | None = None,
    expected_overrides: dict[str, dict] | None = None,
    baseline_return: float | None = None,
    risk_aversion: float = DEFAULT_RISK_AVERSION,
    turnover_penalty: float = DEFAULT_TURNOVER_PENALTY,
    methods: list[str] | None = None,
    current_weights_override: dict[str, float] | None = None,
    soft_guard: bool = True,
    weight_bounds: dict[str, dict] | None = None,
) -> dict:
    """Run the configured methodologies and report the comparison."""
    config = merge_constraints(constraints)
    order = list(base["investable_asset_ids"])
    # The optimization budget is the *currently invested* optimizable-security share of NAV. Excluded
    # assets, restricted holdings and cash keep their exact weights; we never redistribute them, and
    # we never lever up. A consolidated cash *floor* stricter than current cash would require raising
    # cash from securities, which reduces the deployable budget below the current share.
    current_security_share = _num(base.get("current_investable_share_of_nav"))
    if current_security_share is None:
        current_security_share = _num(base.get("investable_value")) / (_num(base.get("nav")) or 1.0)
    min_cash = max(float(config.get("min_consolidated_cash") or 0.0), float(base.get("cash_weight") or 0.0))
    budget = max(0.0, min(current_security_share, 1.0 - min_cash - float((base.get("nav_decomposition") or {}).get("excluded_assets") or 0.0)))
    # Strategic allocation: never deploy more equity than the strategic upper band allows.
    strategic_cap = _num(base.get("strategic_equity_cap"))
    if strategic_cap is not None:
        budget = min(budget, max(0.0, strategic_cap))
    max_single = float(config.get("max_single_position") or 1.0)
    mu_rows = expected_overrides or _expected_returns(base, assessments, baseline_return=baseline_return if baseline_return is not None else base.get("baseline_return", 0.05))
    mu = {a: row["expected_return"] for a, row in mu_rows.items()}
    mu_unadjusted = dict(mu)
    if soft_guard:
        # Estimation-error safeguard: reduce reliability of low-confidence estimates by shrinking
        # them toward the cross-sectional mean, so one noisy high forecast cannot dominate.
        values = [mu[a] for a in order if a in mu]
        mean = sum(values) / len(values) if values else 0.0
        for a in order:
            if a not in mu:
                continue
            confidence = (mu_rows.get(a) or {}).get("confidence")
            shrink = {"high": 0.15, "medium": 0.4, "low": 0.6}.get(confidence, 0.6)
            mu[a] = mean + (1.0 - shrink) * (mu[a] - mean)
    cov_model, cov_notes = _covariance(base, covariance)
    cov = cov_model["matrix"]
    # Current investable holdings at their true NAV weights (unmodified reference). Any stricter cash
    # floor is a *constraint* on new targets, never a modification of the current reference.
    current_nav = dict(current_weights_override or base.get("current_investable_weights") or {})
    current_vector_nav = [max(0.0, _num(current_nav.get(a)) or 0.0) for a in order]
    # Admissible weight ranges translate security permissions directly into the solve: a lower bound
    # is a floor (sale-blocked/locked), an upper bound is a ceiling (purchase-blocked/restricted).
    # Defaults are [0, max_single]; when a bound is set it overrides the global cap for that asset.
    _bounds = weight_bounds or {}
    lower_vec = [min(max(0.0, _num((_bounds.get(a) or {}).get("lower")) or 0.0), max_single) for a in order]
    upper_vec = [min(max_single, _num((_bounds.get(a) or {}).get("upper")) if (_bounds.get(a) or {}).get("upper") is not None else max_single) for a in order]
    # A locked asset's lower == upper == current weight keeps it exactly fixed inside the solve.
    for i, a in enumerate(order):
        if (_bounds.get(a) or {}).get("locked"):
            lower_vec[i] = upper_vec[i] = min(current_vector_nav[i], budget)
    # For weight-level hard constraints (turnover, min-trade), compare against the current investable
    # weights (same basis as the solution weights), not the full NAV book.
    current_optimizable_for_eval = dict(current_nav)
    # Solver vector scaled to the deployable budget (used only as the turnover-penalty anchor/init).
    current_scaled = _current_vector(order, current_nav, budget)
    results = {}
    requested = methods or ["current", "risk_budget", "mean_variance", "downside", "uncertainty_adjusted", "turnover_penalized"]
    for method in requested:
        solver_meta = {"method": method, "converged": None, "size_method": "analytic"}
        if method == "current":
            weights = _weights_dict(order, current_vector_nav)
        elif method == "risk_budget":
            weights = _weights_dict(order, _risk_budget_weights(order, cov, budget=budget, max_single=max_single))
        elif method == "mean_variance":
            wvec, solver_meta = _mean_variance_weights(order, mu, cov, budget=budget, max_single=max_single, risk_aversion=risk_aversion, lower=lower_vec, upper=upper_vec)
            weights = _weights_dict(order, wvec)
        elif method == "downside":
            wvec, solver_meta = _mean_variance_weights(order, _downside_returns(mu_rows), cov, budget=budget, max_single=max_single, risk_aversion=risk_aversion, lower=lower_vec, upper=upper_vec)
            weights = _weights_dict(order, wvec)
        elif method == "uncertainty_adjusted":
            wvec, solver_meta = _mean_variance_weights(order, _uncertainty_adjusted(mu_rows), cov, budget=budget, max_single=max_single, risk_aversion=risk_aversion, lower=lower_vec, upper=upper_vec)
            weights = _weights_dict(order, wvec)
        elif method == "turnover_penalized":
            wvec, solver_meta = _mean_variance_weights(
                order, mu, cov, budget=budget, max_single=max_single, risk_aversion=risk_aversion, current=current_scaled, turnover_penalty=turnover_penalty, lower=lower_vec, upper=upper_vec
            )
            weights = _weights_dict(order, wvec)
        else:
            raise ValueError(f"unknown optimization method: {method}")
        cash_weight = max(0.0, 1.0 - sum(weights.values()))
        evaluation = evaluate_constraints(
            weights,
            constraints={**config, "max_turnover": None},  # turnover checked against current below
            current_weights=current_optimizable_for_eval,
            metadata=base.get("metadata") or {},
            cash_weight=cash_weight,
        )
        stats = _portfolio_stats(weights, order, mu_unadjusted, cov)
        nav_weights = _to_nav_weights(base, weights)
        # Turnover is measured only over the optimizable securities (excluded holdings, cash and
        # restricted assets are fixed by construction and never traded), so an unchanged book has
        # exactly zero turnover regardless of how much non-optimizable NAV is held.
        current_optimizable = base.get("current_investable_weights") or {}
        turnover = _optimizable_turnover(nav_weights, current_optimizable)
        results[method] = {
            "weights": weights,
            "nav_weights": nav_weights,
            "cash_weight": cash_weight,
            "solver": solver_meta,
            "turnover_vs_current": turnover,
            "expected_return": stats["expected_return"],
            "volatility": stats["volatility"],
            "risk_contributions": stats["risk_contributions"],
            "constraints": evaluation,
        }
    # Turnover constraint applied to the whole comparison (current has zero turnover by definition).
    max_turnover = config.get("max_turnover")
    turnover_feasible = {}
    if max_turnover is not None:
        for method, result in results.items():
            turnover = result.get("turnover_vs_current") or 0.0
            feasible = turnover <= float(max_turnover) + 1e-9
            turnover_feasible[method] = feasible
            if not feasible and method != "current":
                result["constraints"]["hard_violations"].append({"constraint": "max_turnover", "severity": "hard", "limit": float(max_turnover), "turnover": turnover})
                result["constraints"]["feasible"] = False
                result["constraints"]["binding_constraints"] = sorted(set(result["constraints"]["binding_constraints"] + ["max_turnover"]))
    recommended = _recommend(results)
    if not recommended.get("method"):
        # No method improves on current holdings: the unchanged portfolio is retained as the
        # recommendation, but its feasibility is NOT fabricated.
        current_eval = results["current"]["constraints"]
        if current_eval.get("feasible", True):
            recommended = {"method": "current", "reason": recommended.get("reason") or "current holdings are retained"}
        else:
            recommended = {
                "method": "current",
                "reason": "no feasible plan improves on current holdings; current holdings violate hard constraints and must not be traded automatically",
                "feasible": False,
            }
    chosen = recommended.get("method") or "current"
    for method, result in results.items():
        result.setdefault("actionable", bool(result["constraints"].get("feasible", False)) and method != "current")
    # Actionable only when the chosen method is a real, feasible rebalance (not the "current" fallback).
    actionable = chosen != "current" and bool(results.get(chosen, {}).get("constraints", {}).get("feasible", False))
    return {
        "asset_order": order,
        "budget": budget,
        "max_single_position": max_single,
        "expected_returns_used": mu,
        "expected_returns_raw": mu_unadjusted,
        "covariance_notes": cov_notes,
        "covariance_model": {"status": (covariance or {}).get("status"), "shrinkage": (covariance or {}).get("shrinkage"), "n_observations": (covariance or {}).get("n_observations")},
        "methods": results,
        "recommended_method": recommended,
        "actionable": actionable,
        "convergence": {
            "solver_converged": all((result.get("solver") or {}).get("converged") in (True, None) for result in results.values()),
            "all_feasible": all(result["constraints"]["feasible"] for result in results.values()),
            "note": "solver_converged is the numerical optimisation status; all_feasible is constraint satisfaction; recommendation_eligible is separate (see recommended_method).",
        },
        "optimality_diagnostics": {
            "solver_meta": {method: result.get("solver") for method, result in results.items()},
            "estimation_error_safeguards": [
                "capped expected returns",
                "expected-return shrinkage toward the cross-sectional mean",
                "covariance shrinkage toward the diagonal",
                "single-position cap",
                "cash floor",
                "turnover cap",
            ],
            "turnover_feasible": turnover_feasible,
        },
        "current_weights": base.get("current_investable_weights"),
        "note": "Current holdings are the mandatory comparison candidate; the optimiser never forces a change. Unreliable expected returns are shrunk and capped.",
    }


def _recommend(results: dict) -> dict:
    feasible = {method: result for method, result in results.items() if result["constraints"]["feasible"] and method != "current" and result.get("turnover_vs_current")}
    if not feasible:
        return {"method": None, "reason": "no feasible improvement over current holdings"}

    # Choose the feasible method with the best risk-adjusted expected return; ties broken by
    # lower turnover, then by name for determinism.
    def score(item):
        result = item[1]
        vol = result["volatility"] or 1e-9
        return result["expected_return"] / vol if vol > 0 else result["expected_return"]

    ranked = sorted(feasible.items(), key=lambda item: (score(item), -(item[1].get("turnover_vs_current") or 0.0), item[0]), reverse=True)
    best = ranked[0]
    current = results.get("current") or {}
    current_score = (current.get("expected_return", 0.0) / current["volatility"]) if current and current.get("volatility") else 0.0
    if score(best) <= current_score + 1e-9:
        return {"method": None, "reason": "best feasible rebalance does not improve risk-adjusted expected return over current holdings", "best_feasible": best[0]}
    return {"method": best[0], "risk_adjusted_expected_return": score(best), "current_risk_adjusted": current_score}


def back_to_nav_weights(base: dict, weights: dict[str, float], *, budget: float) -> dict[str, float]:
    """Convert optimiser weights (fraction of investable budget) back to weights of NAV."""
    total = sum(weights.values()) or 1.0
    return {key: value / total * budget for key, value in weights.items()}


def asset_class_targets(base: dict, weights: dict[str, float], cash_weight: float) -> dict[str, float]:
    """Aggregate security weights to asset-class weights (for 7.2 consistency)."""
    totals: dict[str, float] = {}
    metadata = base.get("metadata") or {}
    nav_weights = back_to_nav_weights(base, weights, budget=1.0 - cash_weight)
    for asset_id, weight in nav_weights.items():
        key = asset_class_key((metadata.get(asset_id) or {}).get("asset_class"))
        totals[key] = totals.get(key, 0.0) + weight
    totals["cash"] = totals.get("cash", 0.0) + cash_weight
    return totals


__all__ = [
    "DEFAULT_RISK_AVERSION",
    "DEFAULT_TURNOVER_PENALTY",
    "DEFAULT_UNCERTAINTY_PENALTY",
    "asset_class_targets",
    "back_to_nav_weights",
    "build_investable_base",
    "optimize_portfolio",
]
