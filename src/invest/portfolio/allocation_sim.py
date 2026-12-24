"""Milestone 7.2D — allocation simulations, stress scenarios and robustness.

Pure-stdlib, deterministic (``random.Random(seed)``) and offline. All public
functions return plain JSON-serialisable dicts/lists built on the fixed asset
classes in :mod:`invest.portfolio.allocation`.
"""

from __future__ import annotations

import hashlib
import json
import math
import random

from .allocation import ASSET_ORDER, correlation_matrix

DEFAULT_INFLATION = 0.02
PERIODS_PER_YEAR_MONTHLY = 12
_ALL_COLS = list(range(len(ASSET_ORDER)))


def _round(value: float, digits: int = 6) -> float:
    return round(float(value), digits)


# ---------------------------------------------------------------------------
# Shared covariance model — one object carried through every risk consumer so
# candidate construction, scoring, current/proposed risk, risk contributions,
# tactical tracking error, Monte Carlo, drawdown and robustness all use the
# *same* matrix (never a silent static reconstruction).
# ---------------------------------------------------------------------------

COVARIANCE_MODEL_VERSION = "1"


def _matrix_fingerprint(matrix: list[list[float]], extra: dict | None = None) -> str:
    """Deterministic short fingerprint of an ordered covariance matrix (finite floats)."""
    rows = [[0.0 if not math.isfinite(v) else round(float(v), 12) for v in row] for row in matrix]
    payload = json.dumps({"rows": rows, "extra": extra or {}}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def covariance_model(matrix: list[list[float]], *, source: str, method: str | None = None, meta: dict | None = None) -> dict:
    """Wrap a covariance matrix over :data:`ASSET_ORDER` into the shared model record.

    ``matrix`` must be a square PSD matrix ordered exactly by :data:`ASSET_ORDER`.
    ``meta`` may carry provenance (asset_ids, coverage, observation window,
    fallback assumptions, estimation confidence) which is retained for reporting.
    """
    n = len(ASSET_ORDER)
    if len(matrix) != n or any(len(row) != n for row in matrix):
        raise ValueError(f"covariance matrix must be {n}x{n} in ASSET_ORDER order")
    meta = dict(meta or {})
    fingerprint = _matrix_fingerprint(matrix, {"order": list(ASSET_ORDER), "source": source, "method": method})
    return {
        "matrix": [list(row) for row in matrix],
        "asset_order": list(ASSET_ORDER),
        "source": source,
        "method": method,
        "fingerprint": fingerprint,
        "meta": meta,
        "model_version": COVARIANCE_MODEL_VERSION,
    }


def covariance_model_from_override(vols: dict[str, float], override: dict | None) -> dict:
    """Build the shared covariance model from an empirical override or the static fallback.

    Reuses :func:`invest.portfolio.allocation._build_covariance` so the *same* hybrid
    embedding (empirical sub-block + static variance / zero cross-correlation for
    missing classes) is used everywhere. Missing-class zero cross-correlation is
    recorded in ``meta['artificial_diversification_classes']`` so callers can assess it.
    """
    from .allocation import _build_covariance
    from .allocation import covariance_matrix as _static_cov  # local import to avoid cycle

    static = _static_cov(vols)
    matrix, meta = _build_covariance(vols, override)
    missing = [a for a in ASSET_ORDER if a not in (meta.get("empirical_asset_ids") or [])] if meta.get("source") == "empirical_hybrid" else []
    meta = dict(meta)
    meta["artificial_diversification_classes"] = missing
    meta["artificial_diversification_note"] = (
        "Classes without an empirical proxy use the static variance with ZERO cross-correlation. This can overstate diversification for: " + (", ".join(missing) if missing else "none")
        if missing
        else "No cross-correlation was zeroed by default; the empirical block covers every class."
    )
    if meta.get("source") == "static_fallback":
        meta.setdefault("window", None)
        meta.setdefault("n_obs", None)
    base = {"source": meta.get("source"), "method": meta.get("method")}
    model = covariance_model(matrix, source=meta.get("source") or "static", method=meta.get("method"), meta={**meta})
    model["static_matrix"] = static
    model["fingerprint_static"] = _matrix_fingerprint(static, {"order": list(ASSET_ORDER), "source": "static_fallback", "method": "static"})
    return {**model, **base}


def model_portfolio_stats(weights: dict[str, float], model: dict) -> tuple[float, float]:
    """Annual expected-systematic and volatility of ``weights`` under the shared model."""

    cov = model["matrix"]
    w = [float(weights.get(a, 0.0)) for a in ASSET_ORDER]
    var = sum(w[i] * w[j] * cov[i][j] for i in range(len(ASSET_ORDER)) for j in range(len(ASSET_ORDER)))
    return 0.0, math.sqrt(max(0.0, var))


def model_risk_contributions(weights: dict[str, float], model: dict) -> list[float]:
    """Fraction-of-variance risk contributions under the shared model."""
    cov = model["matrix"]
    n = len(ASSET_ORDER)
    w = [float(weights.get(a, 0.0)) for a in ASSET_ORDER]
    port_var = sum(w[i] * w[j] * cov[i][j] for i in range(n) for j in range(n))
    port_vol = math.sqrt(max(0.0, port_var))
    if port_vol <= 1e-12:
        return [0.0] * n
    return [w[i] * (sum(cov[i][j] * w[j] for j in range(n)) / port_vol) / port_vol for i in range(n)]


def model_tracking_error(weights: dict[str, float], benchmark: dict[str, float], model: dict) -> dict:
    """Ex-ante tracking error (volatility of active return) of ``weights`` vs ``benchmark``."""
    active = [float(weights.get(a, 0.0)) - float(benchmark.get(a, 0.0)) for a in ASSET_ORDER]
    cov = model["matrix"]
    var = sum(active[i] * active[j] * cov[i][j] for i in range(len(ASSET_ORDER)) for j in range(len(ASSET_ORDER)))
    n = len(ASSET_ORDER)
    port_var = sum(float(weights.get(ASSET_ORDER[i], 0.0)) * float(weights.get(ASSET_ORDER[j], 0.0)) * cov[i][j] for i in range(n) for j in range(n))
    active_var = max(0.0, var)
    return {
        "tracking_error_annual": round(math.sqrt(active_var), 6),
        "tracking_error_fraction_of_risk": round(math.sqrt(active_var) / math.sqrt(port_var), 6) if port_var > 1e-15 else None,
        "covariance_fingerprint": model["fingerprint"],
    }


# ---------------------------------------------------------------------------
# Common-random-numbers simulation core
# ---------------------------------------------------------------------------


def _gauss(rng: random.Random, count: int) -> list[float]:
    """``count`` standard normals in one call, bit-identical to repeated ``rng.gauss(0.0, 1.0)``.

    Uses the same Box-Muller transform CPython 3.12 uses (``sqrt(-2 * log(1 - y))`` with the
    ``2*pi*x`` angle drawn first), consumes the uniforms in the same order and carries the
    cached even value in ``gauss_next`` just like chained ``gauss`` calls. Both the values
    and the resulting generator state are therefore identical to ``count`` successive
    ``rng.gauss(0.0, 1.0)`` calls, while producing a whole pair per pass with local
    ``random``/``math`` lookups runs several times faster in this hot loop.
    """
    random_double = rng.random
    sqrt = math.sqrt
    log = math.log
    sin = math.sin
    cos = math.cos
    twopi = 2.0 * math.pi
    out: list[float] = []
    append = out.append
    cached: float | None = rng.gauss_next  # carries over exactly as chained gauss() calls do
    for _ in range(count):
        if cached is not None:
            append(cached)
            cached = None
            continue
        x2pi = random_double() * twopi
        g2rad = sqrt(-2.0 * log(1.0 - random_double()))
        append(cos(x2pi) * g2rad)
        cached = sin(x2pi) * g2rad
    rng.gauss_next = cached
    return out[:count]


def _standard_normals(rng: random.Random, n_paths: int, n_periods: int, k: int) -> list[list[list[float]]]:
    """Draw a fixed [path][period][asset] block of standard normals (shared across candidates)."""
    width = n_periods * k
    if width <= 0:
        return []
    return [[flat[i : i + k] for i in range(0, width, k)] for flat in (_gauss(rng, width) for _ in range(n_paths))]


def _cholesky_active(model: dict, active: list[str], ppy: int) -> list[list[float]]:
    """Per-period Cholesky factor of the shared covariance restricted to ``active`` assets."""
    idx = {a: i for i, a in enumerate(ASSET_ORDER)}
    cov = model["matrix"]
    k = len(active)
    per_period = [[cov[idx[active[i]]][idx[active[j]]] / ppy for j in range(k)] for i in range(k)]
    return _cholesky(per_period)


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


def simulate_paths(
    model: dict,
    weights: dict[str, float],
    mu: dict[str, float],
    *,
    horizon_years: int = 10,
    n_paths: int = 3000,
    periods_per_year: int = 12,
    seed: int = 11,
    normals: list[list[list[float]]] | None = None,
    active_assets: list[str] | None = None,
    inflation: float = 0.02,
    include_drawdown_series: bool = True,
) -> dict:
    """Simulate one allocation on the shared covariance model, returning per-path drawdowns and wealth.

    Uses a fixed block of standard normals (common random numbers) so two candidates with
    the same ``active_assets`` and ``normals`` share identical shocks — the only difference
    is the weights, giving a paired comparison. The SAME set of simulated paths feeds both
    the drawdown percentiles and the exceedance frequencies *and* the terminal-wealth
    percentiles, so they are mutually consistent by construction.

    ``drawdown_paths`` are per-path max drawdowns (peak-to-trough fraction of a unit-wealth
    path); ``terminal_real``/``terminal_nominal`` are per-path terminal wealth (deflated
    when ``inflation`` given). Returns raw arrays (callers decide rounding/summary).
    ``drawdown_series`` (the within-path history) is only built when
    ``include_drawdown_series`` is true; it never affects any other output.
    """
    active = active_assets if active_assets is not None else [a for a in ASSET_ORDER if abs(float(weights.get(a, 0.0))) > 0.0]
    idx = {a: i for i, a in enumerate(ASSET_ORDER)}
    ppy = max(1, int(periods_per_year))
    n_periods = max(1, round(horizon_years * ppy))
    k = len(active)
    lower = _cholesky_active(model, active, ppy) if k else []
    w = [float(weights.get(a, 0.0)) for a in active]
    mu_period = [float(mu.get(a, 0.0)) / ppy for a in active]
    # Align the shared normals to the active set (draw full-ASSET_ORDER block, subset columns).
    if normals is None:
        normals = _standard_normals(random.Random(seed), n_paths, n_periods, len(ASSET_ORDER))
    cols = [idx[a] for a in active]
    # Precompute the portfolio return as a linear combination of the shocks:
    # port_ret = base + sum(coeff[j] * shocks[j]), where coeff absorbs w, lower and mu.
    coeff = [math.fsum(w[i] * lower[i][j] for i in range(j, k)) for j in range(k)]
    base = math.fsum(w[i] * mu_period[i] for i in range(k))
    deflation = (1.0 + float(inflation)) ** horizon_years

    drawdowns: list[float] = []
    terminal_nominal: list[float] = []
    terminal_real: list[float] = []
    max_dd_paths: list[list[float]] = []
    for p in range(n_paths):
        wealth = 1.0
        peak = 1.0
        max_dd = 0.0
        dd_path = [] if include_drawdown_series else None
        shocks_all = normals[p]
        if k == 8 and cols == _ALL_COLS:  # standard 8-asset case: unrolled dot product
            c0, c1, c2, c3, c4, c5, c6, c7 = coeff
            for period in range(n_periods):
                z = shocks_all[period]
                port_ret = base + c0 * z[0] + c1 * z[1] + c2 * z[2] + c3 * z[3] + c4 * z[4] + c5 * z[5] + c6 * z[6] + c7 * z[7]
                wealth *= 1.0 + port_ret
                if wealth > peak:
                    peak = wealth
                dd = (peak - wealth) / peak if peak > 0.0 else 0.0
                if dd > max_dd:
                    max_dd = dd
                if dd_path is not None:
                    dd_path.append(dd)
        elif k:
            for period in range(n_periods):
                z = shocks_all[period]
                port_ret = base + sum(c * z[col] for c, col in zip(coeff, cols, strict=True))
                wealth *= 1.0 + port_ret
                if wealth > peak:
                    peak = wealth
                dd = (peak - wealth) / peak if peak > 0.0 else 0.0
                if dd > max_dd:
                    max_dd = dd
                if dd_path is not None:
                    dd_path.append(dd)
        elif dd_path is not None:
            dd_path = [0.0] * n_periods
        drawdowns.append(max_dd)
        terminal_nominal.append(wealth)
        terminal_real.append(wealth / deflation)
        if dd_path is not None:
            max_dd_paths.append(dd_path)
    return {
        "drawdown_paths": drawdowns,
        "terminal_nominal": terminal_nominal,
        "terminal_real": terminal_real,
        "drawdown_series": max_dd_paths,
        "n_paths": n_paths,
        "n_periods": n_periods,
        "periods_per_year": ppy,
        "horizon_years": horizon_years,
    }


def exceedance_statistics(drawdown_paths: list[float], threshold: float) -> dict:
    """Empirical frequency that a per-path max drawdown exceeds ``threshold``.

    Returns path count, exceedance count, empirical frequency and a 95% Wilson score
    confidence interval. Zero observed exceedances does NOT imply zero true risk — the
    Wilson upper bound reports the plausible worst-case frequency given the sample size.
    """
    n = len(drawdown_paths)
    if n == 0:
        return {"n_paths": 0, "n_exceedances": 0, "empirical_frequency": None, "ci95_low": None, "ci95_high": None}
    exceed = sum(1 for d in drawdown_paths if d > threshold + 1e-12)
    p = exceed / n
    # Wilson score interval (z = 1.96), well-behaved at 0 and 1.
    z = 1.959963985
    denom = 1.0 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(max(0.0, p * (1.0 - p) / n + z * z / (4 * n * n))) / denom
    return {
        "n_paths": n,
        "n_exceedances": exceed,
        "empirical_frequency": _round(p),
        "ci95_low": _round(max(0.0, centre - half)),
        "ci95_high": _round(min(1.0, centre + half)),
        "threshold": _round(threshold),
    }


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
    model: dict | None = None,
    include_drawdown_paths: bool = True,
) -> dict:
    """Parametric multivariate normal simulation of a unit-wealth portfolio.

    Correlated asset returns are drawn from the supplied annual ``mu`` and the SHARED
    covariance ``model`` (``model['matrix']``, ordered by :data:`ASSET_ORDER`); when no
    model is supplied the static ``correlation_matrix()`` and ``vol`` are used, labelled
    in ``covariance_fingerprint`` so callers can see which matrix produced the numbers.
    Scaled to ``periods_per_year`` periods (monthly when 12, annual when 1). Starting
    wealth is 1.0. ``contributions``/``withdrawals`` are cash flows per period;
    sequence-of-returns risk is captured. Terminal wealth is reported nominally and in
    real terms. Depletion occurs when wealth reaches zero at any point in the path.

    ``drawdown_paths`` (per-path max drawdowns) are returned so the same simulated paths
    that produce the percentiles also drive empirical exceedance frequencies, rather than
    a separate simulation of a different size.
    """
    contrib_per_period = float(contributions) if contributions is not None else 0.0
    withdraw_per_period = float(withdrawals) if withdrawals is not None else 0.0
    ppy = max(1, int(periods_per_year))
    n_periods = max(1, round(horizon_years * ppy))

    index = {asset: i for i, asset in enumerate(ASSET_ORDER)}
    active = [a for a in ASSET_ORDER if abs(float(weights.get(a, 0.0))) > 0.0]
    w_active = [float(weights.get(a, 0.0)) for a in active]
    if model is not None:
        lower = _cholesky_active(model, active, ppy) if active else []
        fingerprint = model.get("fingerprint")
        cov_source = model.get("source")
    else:
        rho = correlation_matrix()
        vols_period = [float(vol.get(a, 0.0)) / math.sqrt(ppy) for a in active]
        cov_period = [[rho[index[a]][index[b]] * vols_period[i] * vols_period[j] for j, b in enumerate(active)] for i, a in enumerate(active)]
        lower = _cholesky(cov_period) if active else []
        fingerprint = _matrix_fingerprint(correlation_matrix(), {"order": list(ASSET_ORDER), "source": "static_correlation"})
        cov_source = "static_correlation"
    mu_period = [float(mu.get(a, 0.0)) / ppy for a in active]
    active_cols = [index[a] for a in active]
    k = len(active)
    # Portfolio return per period = base + sum(coeff[j] * z_j): precompute the absorbers
    # so each period costs one dot product of at most ``k`` terms instead of a nested loop.
    coeff = [math.fsum(w_active[i] * lower[i][j] for i in range(j, k)) for j in range(k)]
    base = math.fsum(w_active[i] * mu_period[i] for i in range(k))
    cash_flow = contrib_per_period - withdraw_per_period

    rng = random.Random(seed)
    nominal_terminal: list[float] = []
    real_terminal: list[float] = []
    max_drawdowns: list[float] = []
    depleted_count = 0
    deflation = (1.0 + float(inflation)) ** horizon_years
    # Unrolled dot product for the standard 8-asset case removes the per-period generator/sum
    # overhead; draws stay lazy per period so an early depletion break consumes the generator
    # exactly as the original per-period loop did.
    full_block = k == 8 and active_cols == _ALL_COLS
    if full_block:
        c0, c1, c2, c3, c4, c5, c6, c7 = coeff

    for _ in range(n_sims):
        wealth = 1.0
        peak = 1.0
        max_drawdown = 0.0
        depleted = False
        for _period in range(n_periods):
            if k:
                raw = _gauss(rng, 8)
                if full_block:
                    portfolio_return = base + c0 * raw[0] + c1 * raw[1] + c2 * raw[2] + c3 * raw[3] + c4 * raw[4] + c5 * raw[5] + c6 * raw[6] + c7 * raw[7]
                else:
                    portfolio_return = base + sum(c * raw[col] for c, col in zip(coeff, active_cols, strict=True))
            else:
                portfolio_return = 0.0
            wealth *= 1.0 + portfolio_return
            wealth += cash_flow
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

    result = {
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
        "covariance_fingerprint": fingerprint,
        "covariance_source": cov_source,
        "sequence_risk_note": (
            "Sequence-of-returns risk: early losses combined with withdrawals permanently reduce terminal wealth "
            "more than the same average return experienced after withdrawals; simulated paths draw returns and "
            "cash flows period by period in random order."
        ),
    }
    if include_drawdown_paths:
        result["drawdown_paths"] = max_drawdowns
    return result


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
