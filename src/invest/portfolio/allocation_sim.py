"""Milestone 7.2D — allocation simulations, stress scenarios and robustness.

Pure-stdlib, deterministic (``random.Random(seed)``) and offline. All public
functions return plain JSON-serialisable dicts/lists built on the fixed asset
classes in :mod:`invest.portfolio.allocation`.
"""

from __future__ import annotations

import math
import random

from .allocation import ASSET_ORDER, correlation_matrix

DEFAULT_INFLATION = 0.02
PERIODS_PER_YEAR_MONTHLY = 12


def _round(value: float, digits: int = 6) -> float:
    return round(float(value), digits)


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * pct / 100.0
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return ordered[lower]
    weight = rank - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def _wealth_summary(values: list[float]) -> dict:
    return {
        "p05": _round(_percentile(values, 5)),
        "p25": _round(_percentile(values, 25)),
        "median": _round(_percentile(values, 50)),
        "p75": _round(_percentile(values, 75)),
        "p95": _round(_percentile(values, 95)),
        "mean": _round(sum(values) / len(values)) if values else 0.0,
    }


def _covariance_matrix(vol: dict[str, float], correlations: list[list[float]] | None = None) -> list[list[float]]:
    n = len(ASSET_ORDER)
    rho = correlations if correlations is not None else correlation_matrix()
    vols = [float(vol.get(a, 0.0)) for a in ASSET_ORDER]
    return [[rho[i][j] * vols[i] * vols[j] for j in range(n)] for i in range(n)]


def _moments_for_weights(
    weights: dict[str, float],
    mu: dict[str, float],
    vol: dict[str, float],
    cov: list[list[float]] | None = None,
    correlations: list[list[float]] | None = None,
) -> tuple[float, float]:
    if cov is None:
        cov = _covariance_matrix(vol, correlations)
    n = len(ASSET_ORDER)
    w = [float(weights.get(a, 0.0)) for a in ASSET_ORDER]
    expected = sum(w[i] * float(mu.get(ASSET_ORDER[i], 0.0)) for i in range(n))
    variance = sum(w[i] * w[j] * cov[i][j] for i in range(n) for j in range(n))
    return expected, math.sqrt(max(0.0, variance))


def _cholesky(matrix: list[list[float]]) -> list[list[float]]:
    n = len(matrix)
    lower = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1):
            total = sum(lower[i][k] * lower[j][k] for k in range(j))
            if i == j:
                pivot = matrix[i][i] - total
                lower[i][j] = math.sqrt(pivot) if pivot > 1e-15 else 1e-8
            elif lower[j][j] > 1e-15:
                lower[i][j] = (matrix[i][j] - total) / lower[j][j]
    return lower


def portfolio_moments(mu: dict[str, float], vol: dict[str, float], cov_or_none: list[list[float]] | dict | None = None) -> dict:
    """Expected annual return and volatility of the equal-weighted asset-class mix.

    When ``cov_or_none`` is omitted, covariance is derived from ``correlation_matrix()``
    and the supplied ``vol`` dict. A covariance matrix in ``ASSET_ORDER`` order (or a
    nested asset-class dict) may be supplied instead.
    """
    cov = [[float((cov_or_none.get(a) or {}).get(b, 0.0)) for b in ASSET_ORDER] for a in ASSET_ORDER] if isinstance(cov_or_none, dict) else cov_or_none
    keys = [a for a in ASSET_ORDER if a in mu or a in vol]
    weights = {a: (1.0 / len(keys) if keys else 0.0) for a in keys}
    expected, volatility = _moments_for_weights(weights, mu, vol, cov=cov)
    return {"expected_return_annual": _round(expected), "volatility_annual": _round(volatility)}


def block_bootstrap_returns(
    portfolio_returns: list[float],
    *,
    n_sims: int = 2000,
    horizon_years: int = 10,
    block_size: int = 6,
    seed: int = 7,
) -> dict:
    """Circular block bootstrap of a monthly per-period return series.

    Each simulated path compounds ``horizon_years * 12`` monthly periods by drawing
    contiguous circular blocks of length ``block_size``, preserving autocorrelation
    and volatility clustering within blocks. ``prob_exceed_inflation`` compares the
    cumulative nominal return against 2% annual inflation over the horizon.
    """
    returns = [float(r) for r in portfolio_returns]
    if block_size <= 0:
        raise ValueError("block_size must be positive")
    if len(returns) < block_size:
        return {"status": "insufficient_observations"}

    n_obs = len(returns)
    n_periods = max(1, round(horizon_years * PERIODS_PER_YEAR_MONTHLY))
    rng = random.Random(seed)
    cumulative: list[float] = []
    for _ in range(n_sims):
        wealth = 1.0
        remaining = n_periods
        while remaining > 0:
            start = rng.randrange(n_obs)
            take = min(block_size, remaining)
            for offset in range(take):
                wealth *= 1.0 + returns[(start + offset) % n_obs]
                if wealth < 0.0:
                    wealth = 0.0
            remaining -= take
        cumulative.append(wealth - 1.0)

    inflation_threshold = (1.0 + DEFAULT_INFLATION) ** horizon_years - 1.0
    if n_sims > 0:
        mean_cumulative = sum(cumulative) / n_sims
        prob_loss = sum(1 for c in cumulative if c < 0.0) / n_sims
        prob_exceed_inflation = sum(1 for c in cumulative if c > inflation_threshold) / n_sims
        median_cumulative = _percentile(cumulative, 50)
        p05 = _percentile(cumulative, 5)
        p25 = _percentile(cumulative, 25)
        p75 = _percentile(cumulative, 75)
        p95 = _percentile(cumulative, 95)
    else:
        mean_cumulative = median_cumulative = p05 = p25 = p75 = p95 = 0.0
        prob_loss = prob_exceed_inflation = 0.0

    histogram = []
    if cumulative:
        lo = min(cumulative)
        hi = max(cumulative)
        if hi <= lo:
            histogram = [{"bucket_lo": _round(lo), "bucket_hi": _round(hi), "count": n_sims}]
        else:
            n_buckets = 20
            width = (hi - lo) / n_buckets
            counts = [0] * n_buckets
            for value in cumulative:
                index = int((value - lo) / width)
                index = min(max(index, 0), n_buckets - 1)
                counts[index] += 1
            histogram = [
                {
                    "bucket_lo": _round(lo + i * width),
                    "bucket_hi": _round(lo + (i + 1) * width),
                    "count": counts[i],
                }
                for i in range(n_buckets)
            ]

    return {
        "n_sims": n_sims,
        "horizon_years": horizon_years,
        "periods_per_year": PERIODS_PER_YEAR_MONTHLY,
        "mean_cumulative_return": _round(mean_cumulative),
        "median_cumulative_return": _round(median_cumulative),
        "p05": _round(p05),
        "p25": _round(p25),
        "p75": _round(p75),
        "p95": _round(p95),
        "prob_loss": _round(prob_loss),
        "prob_exceed_inflation": _round(prob_exceed_inflation),
        "histogram": histogram,
    }


def monte_carlo_wealth(
    mu: dict[str, float],
    vol: dict[str, float],
    weights: dict[str, float],
    *,
    horizon_years: int = 10,
    n_sims: int = 5000,
    periods_per_year: int = 1,
    withdrawals: float | None = None,
    contributions: float | None = None,
    inflation: float = 0.02,
    seed: int = 11,
    goal: float | None = None,
) -> dict:
    """Parametric multivariate normal simulation of a unit-wealth portfolio.

    Correlated asset returns are drawn from the supplied annual ``mu``/``vol`` and
    ``correlation_matrix()``, scaled to ``periods_per_year`` periods (monthly when
    12, annual when 1). Starting wealth is 1.0. ``contributions`` and
    ``withdrawals`` are cash flows per period; sequence-of-returns risk is captured
    because returns and flows arrive in a random order. Terminal wealth is reported
    both nominally and deflated by ``inflation``. Depletion occurs when wealth
    reaches zero at any point in the path.
    """
    contrib_per_period = float(contributions) if contributions is not None else 0.0
    withdraw_per_period = float(withdrawals) if withdrawals is not None else 0.0
    ppy = max(1, int(periods_per_year))
    n_periods = max(1, round(horizon_years * ppy))

    index = {asset: i for i, asset in enumerate(ASSET_ORDER)}
    active = [a for a in ASSET_ORDER if abs(float(weights.get(a, 0.0))) > 0.0]
    w_active = [float(weights.get(a, 0.0)) for a in active]
    rho = correlation_matrix()
    vols_period = [float(vol.get(a, 0.0)) / math.sqrt(ppy) for a in active]
    mu_period = [float(mu.get(a, 0.0)) / ppy for a in active]
    cov_period = [[rho[index[a]][index[b]] * vols_period[i] * vols_period[j] for j, b in enumerate(active)] for i, a in enumerate(active)]
    lower = _cholesky(cov_period)

    rng = random.Random(seed)
    nominal_terminal: list[float] = []
    real_terminal: list[float] = []
    max_drawdowns: list[float] = []
    depleted_count = 0
    deflation = (1.0 + float(inflation)) ** horizon_years

    for _ in range(n_sims):
        wealth = 1.0
        peak = 1.0
        max_drawdown = 0.0
        depleted = False
        for _period in range(n_periods):
            if active:
                shocks = [rng.gauss(0.0, 1.0) for _ in active]
                asset_returns = [mu_period[i] + sum(lower[i][j] * shocks[j] for j in range(i + 1)) for i in range(len(active))]
                portfolio_return = sum(w_active[i] * asset_returns[i] for i in range(len(active)))
            else:
                portfolio_return = 0.0
            wealth *= 1.0 + portfolio_return
            wealth += contrib_per_period - withdraw_per_period
            if wealth <= 0.0:
                depleted = True
                wealth = 0.0
                max_drawdown = 1.0
                break
            if wealth > peak:
                peak = wealth
            drawdown = (peak - wealth) / peak if peak > 0.0 else 0.0
            if drawdown > max_drawdown:
                max_drawdown = drawdown
        if depleted:
            depleted_count += 1
        nominal_terminal.append(wealth)
        real_terminal.append(wealth / deflation)
        max_drawdowns.append(max_drawdown)

    probability = depleted_count / n_sims if n_sims > 0 else 0.0
    prob_met_goal = None
    if goal is not None and n_sims > 0:
        prob_met_goal = sum(1 for value in real_terminal if value >= goal) / n_sims

    return {
        "n_sims": n_sims,
        "horizon_years": horizon_years,
        "periods_per_year": ppy,
        "real_terminal_wealth": _wealth_summary(real_terminal),
        "nominal_terminal_wealth": _wealth_summary(nominal_terminal),
        "prob_of_depletion": _round(probability),
        "prob_met_goal": _round(prob_met_goal) if prob_met_goal is not None else None,
        "max_drawdown_distribution": {
            "p50": _round(_percentile(max_drawdowns, 50)),
            "p90": _round(_percentile(max_drawdowns, 90)),
            "p95": _round(_percentile(max_drawdowns, 95)),
        },
        "sequence_risk_note": (
            "Sequence-of-returns risk: early losses combined with withdrawals permanently reduce terminal wealth "
            "more than the same average return experienced after withdrawals; simulated paths draw returns and "
            "cash flows period by period in random order."
        ),
    }


def multi_period_projection(
    mu: dict[str, float],
    vol: dict[str, float],
    weights: dict[str, float],
    *,
    horizon_years: int = 10,
    start_wealth: float = 1.0,
    contributions: float = 0.0,
    withdrawals: float = 0.0,
    inflation: float = 0.02,
) -> dict:
    """Deterministic year-by-year median-path projection at the expected annual return."""
    expected_return, _ = _moments_for_weights(weights, mu, vol)
    years = []
    value = float(start_wealth)
    for year in range(1, horizon_years + 1):
        value = value * (1.0 + expected_return) + float(contributions) - float(withdrawals)
        value = max(0.0, value)
        real_value = value / ((1.0 + float(inflation)) ** year)
        years.append({"year": year, "nominal_value": _round(value), "real_value": _round(real_value)})

    ending = years[-1]["nominal_value"] if years else float(start_wealth)
    cagr = _round((ending / start_wealth) ** (1.0 / horizon_years) - 1.0) if start_wealth > 0.0 and ending > 0.0 and horizon_years > 0 else None

    return {
        "years": years,
        "projection": years,
        "cagr": cagr,
        "total_contributed": _round(float(contributions) * horizon_years),
        "total_withdrawn": _round(float(withdrawals) * horizon_years),
    }


def allocation_stress(weights: dict[str, float], scenarios: dict[str, dict[str, float]]) -> dict:
    """Apply asset-class return shocks to an allocation and flag incomplete scenarios."""
    results: dict[str, dict] = {}
    for scenario_name, asset_returns in scenarios.items():
        missing = []
        contributions: dict[str, float] = {}
        portfolio_return = 0.0
        for asset in ASSET_ORDER:
            weight = float(weights.get(asset, 0.0))
            if weight == 0.0:
                continue
            if asset in asset_returns:
                shock = float(asset_returns[asset])
            else:
                shock = 0.0
                missing.append(asset)
            contribution = weight * shock
            contributions[asset] = _round(contribution)
            portfolio_return += contribution
        results[scenario_name] = {
            "portfolio_return": _round(portfolio_return),
            "contributions": contributions,
            "incomplete_scenario": bool(missing),
            "missing_classes": missing,
        }
    return results


def robustness_tests(
    mu: dict[str, float],
    vol: dict[str, float],
    weights: dict[str, float],
    *,
    return_errors: tuple[float, ...] = (-0.02, -0.01, 0.01, 0.02),
    vol_multipliers: tuple[float, ...] = (0.5, 1.5),
    seed: int = 13,
) -> dict:
    """Re-evaluate an allocation under return, volatility and correlation perturbations.

    ``seed`` is recorded for reproducibility; this function evaluates deterministic
    moments analytically and introduces no sampling noise.
    """
    base_return, base_vol = _moments_for_weights(weights, mu, vol)

    return_results = []
    for error in return_errors:
        shifted_mu = {a: float(mu.get(a, 0.0)) + float(error) for a in ASSET_ORDER}
        expected, volatility = _moments_for_weights(weights, shifted_mu, vol)
        return_results.append(
            {
                "error": float(error),
                "expected_return_annual": _round(expected),
                "volatility_annual": _round(volatility),
            }
        )

    vol_results = []
    for multiplier in vol_multipliers:
        scaled_vol = {a: float(vol.get(a, 0.0)) * float(multiplier) for a in ASSET_ORDER}
        expected, volatility = _moments_for_weights(weights, mu, scaled_vol)
        vol_results.append(
            {
                "multiplier": float(multiplier),
                "expected_return_annual": _round(expected),
                "volatility_annual": _round(volatility),
            }
        )

    n = len(ASSET_ORDER)
    stressed_corr = [[1.0 if i == j else 0.9 for j in range(n)] for i in range(n)]
    corr_expected, corr_vol = _moments_for_weights(weights, mu, vol, correlations=stressed_corr)

    return_values = [row["expected_return_annual"] for row in return_results]
    vol_values = [row["volatility_annual"] for row in vol_results]
    missing_mu = [a for a in ASSET_ORDER if a not in mu]
    missing_vol = [a for a in ASSET_ORDER if a not in vol]
    if missing_mu or missing_vol:
        missing_data = (
            f"Missing expected returns for {missing_mu or 'none'} and volatilities for {missing_vol or 'none'} were treated as 0.0; robustness results depend on supplied CMAs and correlations only."
        )
    else:
        missing_data = (
            "No asset classes are missing from the supplied mu/vol inputs; results assume those CMAs and the "
            "correlation model are correct. Parameter and model uncertainty is not observable from data alone."
        )

    return {
        "base": {
            "expected_return_annual": _round(base_return),
            "volatility_annual": _round(base_vol),
        },
        "return_errors": return_results,
        "vol_multipliers": vol_results,
        "correlation_breakdown": {
            "correlation": 0.9,
            "expected_return_annual": _round(corr_expected),
            "volatility_annual": _round(corr_vol),
        },
        "sensitivity": {
            "base_expected_return_annual": _round(base_return),
            "base_volatility_annual": _round(base_vol),
            "expected_return_range": _round(max(return_values) - min(return_values)) if return_values else 0.0,
            "volatility_range": _round(max(vol_values) - min(vol_values)) if vol_values else 0.0,
            "correlation_breakdown_expected_return_delta": _round(corr_expected - base_return),
            "correlation_breakdown_volatility_delta": _round(corr_vol - base_vol),
        },
        "missing_data": missing_data,
        "seed": seed,
    }


def default_stress_scenarios() -> dict[str, dict[str, float]]:
    """Plausible asset-class shock sets for adverse scenarios.

    Only classes expected to genuinely move are listed; omitted weighted classes are
    reported by :func:`allocation_stress` as ``missing_classes`` with
    ``incomplete_scenario`` flagged so callers do not treat them as stress-tested.
    """
    return {
        "global_recession": {
            "equities": -0.25,
            "government_bonds": 0.05,
            "corporate_bonds": -0.08,
            "gold": 0.03,
            "commodities": -0.15,
            "crypto": -0.30,
            "real_estate": -0.15,
        },
        "severe_equity_crash": {
            "equities": -0.35,
            "government_bonds": 0.08,
            "corporate_bonds": -0.10,
            "gold": 0.04,
            "commodities": -0.10,
            "crypto": -0.35,
            "real_estate": -0.15,
        },
        "stagflation": {
            "equities": -0.18,
            "government_bonds": -0.12,
            "corporate_bonds": -0.08,
            "gold": 0.10,
            "commodities": 0.20,
            "crypto": -0.30,
            "real_estate": -0.05,
        },
        "interest_rate_shock": {
            "equities": -0.08,
            "government_bonds": -0.12,
            "corporate_bonds": -0.07,
            "gold": -0.03,
            "crypto": -0.15,
            "real_estate": -0.10,
        },
        "credit_crisis": {
            "equities": -0.20,
            "government_bonds": 0.04,
            "corporate_bonds": -0.15,
            "gold": 0.03,
            "commodities": -0.08,
            "crypto": -0.25,
            "real_estate": -0.12,
        },
        "semiconductor_downturn": {
            "equities": -0.12,
            "corporate_bonds": -0.02,
            "commodities": -0.04,
        },
        "ai_investment_slowdown": {
            "equities": -0.15,
            "corporate_bonds": -0.03,
            "commodities": -0.05,
            "crypto": -0.12,
        },
        "taiwan_disruption": {
            "equities": -0.20,
            "corporate_bonds": -0.08,
            "gold": 0.04,
            "commodities": 0.06,
            "crypto": -0.15,
        },
        "energy_crisis": {
            "equities": -0.12,
            "government_bonds": -0.04,
            "corporate_bonds": -0.05,
            "gold": 0.05,
            "commodities": 0.25,
            "crypto": -0.15,
            "real_estate": -0.04,
        },
        "eur_appreciation": {
            "equities": -0.06,
            "government_bonds": -0.02,
            "corporate_bonds": -0.03,
            "gold": -0.03,
            "commodities": -0.04,
        },
        "eur_depreciation": {
            "equities": 0.05,
            "government_bonds": 0.02,
            "corporate_bonds": 0.02,
            "gold": 0.04,
            "commodities": 0.04,
            "crypto": 0.05,
        },
        "simultaneous_equity_and_bond_losses": {
            "equities": -0.20,
            "government_bonds": -0.08,
            "corporate_bonds": -0.10,
            "gold": -0.02,
            "commodities": -0.04,
            "crypto": -0.25,
            "real_estate": -0.08,
        },
        "gold_decline": {
            "gold": -0.20,
            "commodities": -0.05,
            "crypto": -0.05,
        },
        "crypto_collapse": {
            "equities": -0.06,
            "corporate_bonds": -0.02,
            "gold": 0.02,
            "crypto": -0.70,
        },
    }
