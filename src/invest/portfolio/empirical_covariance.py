# pylint: disable=line-too-long
"""Milestone 7.2 reliability — empirical asset-class covariance.

Estimates asset-class covariance (in the reporting/base currency) from representative
benchmark price series acquired through the existing market-data route, instead of a
static correlation matrix. Supports, and reports, several estimators:

* ``historical`` — sample covariance over a justified window;
* ``shrinkage`` — Ledoit-Wolf-style shrink toward a constant-correlation target
  (noise-scaled), the same family used by the 7.1 empirical risk engine;
* ``stress_regime`` — covariance estimated on the worst decile of benchmark returns;
* ``forward_adjusted`` — historical covariance with a mild volatility uplift when
  current volatility exceeds the historical average;
* ``fallback_static`` — the predefined :data:`invest.portfolio.allocation.DEFAULT_CORRELATIONS`
  matrix, used only when empirical data are inadequate (explicitly labelled).

Every result reports sample size, pairwise overlap, estimation confidence, whether a
PSD correction was applied, missing observations and the data source. Base-currency
returns already embed FX, so no separate FX double count is applied here.
"""

from __future__ import annotations

import math
import statistics

from .allocation import ASSET_ORDER, correlation_matrix

# Representative base-currency benchmark per asset class. Chosen for broad exposure and
# availability; the caller may override. Gold/commodities/crypto are USD-quoted and are
# FX-converted to the base currency by the acquisition helper.
ASSET_CLASS_BENCHMARKS = {
    "equities": "ACWI",
    "government_bonds": "XGLE.DE",
    "corporate_bonds": "IBCI.DE",
    "cash": None,  # synthetic, near-zero volatility
    "gold": "4GLD.DE",
    "commodities": "CEBS.DE",
    "crypto": "BTC-USD",
    "real_estate": "VNQ",  # USD; FX-converted to base
}

MIN_MONTHLY_OBS = 24


def _monthly_returns_from_rows(rows: list[dict]) -> dict[str, float]:
    """Collapse daily rows to month-end returns (date -> monthly return)."""
    by_month: dict[str, float] = {}
    seen: set[str] = set()
    for row in rows:
        d = str(row.get("date") or "")
        close = row.get("close")
        if not d or close is None or close <= 0:
            continue
        month = d[:7]
        by_month[month] = float(close)
        seen.add(month)
    months = sorted(by_month)
    returns = {}
    for i in range(1, len(months)):
        prev = by_month[months[i - 1]]
        cur = by_month[months[i]]
        if prev > 0:
            returns[months[i]] = (cur / prev) - 1.0
    return returns


def _fx_to_base(rows: list[dict], fx_series: dict[str, float] | None, row_currency: str | None, base_currency: str | None) -> list[dict]:
    """Convert a price series to base currency using a base-per-unit FX level map (monthly)."""
    if not fx_series or not row_currency or not base_currency or row_currency.upper() == base_currency.upper():
        return rows
    dates = sorted(fx_series)
    out = []
    for row in rows:
        d = str(row.get("date") or "")[:10]
        idx = _bisect_right(dates, d) - 1
        if idx < 0:
            continue
        rate = fx_series[dates[idx]]
        out.append({**row, "close": float(row["close"]) * rate, "date": d})
    return out


def _bisect_right(seq, value):
    import bisect  # local import

    return bisect.bisect_right(seq, value)


def build_asset_class_returns(series_by_class: dict[str, list[dict]], *, base_currency: str = "EUR", fx_by_currency: dict[str, dict[str, float]] | None = None) -> dict:
    """Turn raw daily price series per class into aligned monthly base-currency returns."""
    per_class_returns: dict[str, dict[str, float]] = {}
    sources = {}
    for cls in ASSET_ORDER:
        rows = series_by_class.get(cls) or []
        if not rows:
            per_class_returns[cls] = {}
            sources[cls] = {"status": "unavailable"}
            continue
        currency = rows[0].get("currency")
        converted = _fx_to_base(rows, (fx_by_currency or {}).get((currency or "").upper()), currency, base_currency)
        rets = _monthly_returns_from_rows(converted)
        per_class_returns[cls] = rets
        sources[cls] = {"status": "ok" if rets else "empty", "currency": currency, "months": len(rets), "fx_converted": bool(currency and currency.upper() != base_currency.upper())}
    return {"per_class_returns": per_class_returns, "sources": sources, "base_currency": base_currency}


def _pairwise(returns_by_class: dict[str, dict[str, float]]) -> tuple[list[str], dict[str, int]]:
    classes = [c for c in ASSET_ORDER if returns_by_class.get(c)]
    overlap = {}
    for i, a in enumerate(classes):
        for j in range(i + 1, len(classes)):
            b = classes[j]
            common = set(returns_by_class[a]) & set(returns_by_class[b])
            overlap[f"{a}|{b}"] = len(common)
    return classes, overlap


def _sample_cov(classes: list[str], returns: dict[str, dict[str, float]]) -> tuple[list[list[float]], list[float], dict[str, int]]:
    n = len(classes)
    # Common dates across all included classes (complete case).
    common_dates = set(returns[classes[0]])
    for c in classes[1:]:
        common_dates &= set(returns[c])
    dates = sorted(common_dates)
    series = {c: [returns[c][d] for d in dates] for c in classes}
    means = [statistics.mean(series[c]) for c in classes]
    dof = max(1, len(dates) - 1)
    cov = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i, n):
            xi, xj = series[classes[i]], series[classes[j]]
            m_i, m_j = means[i], means[j]
            c_ij = sum((xi[k] - m_i) * (xj[k] - m_j) for k in range(len(dates))) / dof
            cov[i][j] = cov[j][i] = c_ij
    return cov, means, {"common_dates": len(dates)}


def _psd_check(matrix: list[list[float]]) -> tuple[bool, float]:
    """Return (is_psd, min_eigenvalue) via a Jacobi eigenvalue estimate (stdlib)."""
    n = len(matrix)
    if n == 0:
        return True, 0.0
    # Gershgorin lower bound as a cheap PSD-ish guarantee, then refine with power iteration on shifted matrix.
    a = [row[:] for row in matrix]
    # Symmetric Jacobi eigenvalue algorithm.
    for _sweep in range(50):
        off = 0.0
        for i in range(n):
            for j in range(i + 1, n):
                off += abs(a[i][j])
        if off < 1e-12:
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
    eig = [a[i][i] for i in range(n)]
    return min(eig) >= -1e-10, min(eig)


def _shrink(cov: list[list[float]], classes: list[str], n_obs: int) -> tuple[list[list[float]], float, float]:
    n = len(classes)
    variances = [max(1e-12, cov[i][i]) for i in range(n)]
    corrs = []
    for i in range(n):
        for j in range(i + 1, n):
            denom = math.sqrt(variances[i] * variances[j])
            if denom > 0:
                corrs.append(cov[i][j] / denom)
    avg_corr = sum(corrs) / len(corrs) if corrs else 0.0
    feasible_lower = -1.0 / max(1, n - 1) if n > 1 else 0.0
    target_corr = max(feasible_lower, min(1.0, avg_corr))
    intensity = min(0.9, max(0.0, n / float(max(1, n_obs))))
    shrunk = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            if i == j:
                shrunk[i][j] = variances[i]
            else:
                target = target_corr * math.sqrt(variances[i] * variances[j])
                shrunk[i][j] = (1.0 - intensity) * cov[i][j] + intensity * target
    return shrunk, intensity, avg_corr


def _annualise(cov: list[list[float]], periods_per_year: int = 12) -> list[list[float]]:
    return [[value * periods_per_year for value in row] for row in cov]


def estimate_asset_class_covariance(
    returns_by_class: dict[str, dict[str, float]],
    *,
    method: str = "shrinkage",
    min_observations: int = MIN_MONTHLY_OBS,
    periods_per_year: int = 12,
    stress_quantile: float = 0.1,
) -> dict:
    """Estimate an annualised asset-class covariance (ordered by ASSET_ORDER subset).

    Returns the covariance for the classes with adequate data, plus full diagnostics
    (sample size, pairwise overlap, confidence, PSD status, missing classes).
    """
    classes = [c for c in ASSET_ORDER if returns_by_class.get(c)]
    _, overlap = _pairwise(returns_by_class)
    if len(classes) < 2:
        return _fallback("insufficient_asset_classes", classes, overlap)
    cov_periodic, _means, diag = _sample_cov(classes, returns_by_class)
    n_obs = diag["common_dates"]
    if n_obs < min_observations:
        return _fallback("insufficient_common_observations", classes, overlap, n_obs=n_obs, min_observations=min_observations)
    method_used = method
    intensity = None
    avg_corr = None
    if method in {"shrinkage", "historical"}:
        if method == "shrinkage":
            cov_periodic, intensity, avg_corr = _shrink(cov_periodic, classes, n_obs)
    elif method == "stress_regime":
        cov_periodic = _stress_cov(classes, returns_by_class, stress_quantile)
    elif method == "forward_adjusted":
        cov_periodic, intensity, avg_corr = _shrink(cov_periodic, classes, n_obs)
        cov_periodic = _vol_uplift(classes, returns_by_class, cov_periodic)
    else:
        method_used = "shrinkage"
        cov_periodic, intensity, avg_corr = _shrink(cov_periodic, classes, n_obs)
    cov_annual = _annualise(cov_periodic, periods_per_year)
    psd, min_eig = _psd_check(cov_annual)
    psd_enforced = False
    if not psd:
        # Nearest-diagonal PSD fix: zero off-diagonals (conservative), documented.
        cov_annual = [[cov_annual[i][j] if i == j else 0.0 for j in range(len(classes))] for i in range(len(classes))]
        psd, min_eig = _psd_check(cov_annual)
        psd_enforced = True
    observations = {c: len(returns_by_class[c]) for c in classes}
    vol_annual = [round(math.sqrt(max(0.0, cov_annual[i][i])), 6) for i in range(len(classes))]
    confidence = _confidence(n_obs, min_observations, psd_enforced)
    return {
        "status": "empirical",
        "method": method_used,
        "asset_ids": classes,
        "covariance": cov_annual,
        "volatility_annual": dict(zip(classes, vol_annual, strict=False)),
        "n_obs": n_obs,
        "pairwise_overlap": overlap,
        "observations_per_class": observations,
        "missing_classes": [c for c in ASSET_ORDER if c not in classes],
        "shrinkage_intensity": intensity,
        "average_correlation": avg_corr,
        "covariance_positive_semidefinite": psd,
        "min_eigenvalue": round(min_eig, 8),
        "psd_enforced": psd_enforced,
        "estimation_confidence": confidence,
        "periods_per_year": periods_per_year,
        "note": "Empirical covariance from representative base-currency benchmark returns; missing classes are reported, not fabricated.",
    }


def _stress_cov(classes: list[str], returns: dict[str, dict[str, float]], quantile: float) -> list[list[float]]:
    common = set(returns[classes[0]])
    for c in classes[1:]:
        common &= set(returns[c])
    dates = sorted(common)
    if not dates:
        return [[0.0] * len(classes) for _ in classes]
    # Stress = worst-quantile months by the equal-weight benchmark.
    portfolio = [(d, statistics.mean(returns[c][d] for c in classes)) for d in dates]
    portfolio.sort(key=lambda kv: kv[1])
    k = max(3, int(len(portfolio) * quantile))
    stress_dates = {d for d, _ in portfolio[:k]}
    filtered = {c: {d: returns[c][d] for d in stress_dates} for c in classes}
    cov, _means, _ = _sample_cov(classes, filtered)
    return cov


def _vol_uplift(classes: list[str], returns: dict[str, dict[str, float]], cov: list[list[float]]) -> list[list[float]]:
    """Scale covariance up if the last 6 months are more volatile than the full sample."""
    common = set(returns[classes[0]])
    for c in classes[1:]:
        common &= set(returns[c])
    dates = sorted(common)
    if len(dates) < 12:
        return cov
    recent = dates[-6:]
    n = len(classes)
    out = [row[:] for row in cov]
    for i, c in enumerate(classes):
        full_vol = statistics.pstdev([returns[c][d] for d in dates]) if len(dates) > 1 else 0.0
        recent_vol = statistics.pstdev([returns[c][d] for d in recent]) if len(recent) > 1 else full_vol
        if full_vol > 1e-9 and recent_vol > full_vol:
            scale = (recent_vol / full_vol) ** 2
            for j in range(n):
                out[i][j] *= scale
    return out


def _confidence(n_obs: int, min_obs: int, psd_enforced: bool) -> str:
    if psd_enforced:
        return "low"
    if n_obs >= 60:
        return "high"
    if n_obs >= max(min_obs, 36):
        return "medium"
    return "low"


def _fallback(reason: str, classes: list[str], overlap: dict, *, n_obs: int | None = None, min_observations: int | None = None) -> dict:
    return {
        "status": "fallback_static",
        "reason": reason,
        "method": "fallback_static",
        "asset_ids": list(ASSET_ORDER),
        "covariance": None,
        "static_correlation_available": True,
        "n_obs": n_obs,
        "minimum_required": min_observations,
        "pairwise_overlap": overlap,
        "missing_classes": [c for c in ASSET_ORDER if c not in classes],
        "estimation_confidence": "low",
        "note": "Empirical covariance inadequate; the static long-run correlation model is the explicit fallback (labelled).",
    }


def covariance_correlation_matrix(covariance: list[list[float]]) -> list[list[float]]:
    n = len(covariance)
    corr = [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]
    vols = [math.sqrt(max(0.0, covariance[i][i])) for i in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            denom = vols[i] * vols[j]
            corr[i][j] = corr[j][i] = covariance[i][j] / denom if denom > 1e-12 else 0.0
    return corr


def default_static_covariance(vols: dict[str, float] | None = None) -> dict:
    """Return the predefined static covariance as an explicit fallback record."""
    from .assumptions import ASSET_VOLATILITY

    vols = vols or ASSET_VOLATILITY
    corr = correlation_matrix()
    vol_list = [float(vols.get(a, 0.1)) for a in ASSET_ORDER]
    cov = [[corr[i][j] * vol_list[i] * vol_list[j] for j in range(len(ASSET_ORDER))] for i in range(len(ASSET_ORDER))]
    return {
        "status": "fallback_static",
        "method": "fallback_static",
        "asset_ids": list(ASSET_ORDER),
        "covariance": cov,
        "volatility_annual": dict(zip(ASSET_ORDER, vol_list, strict=False)),
        "note": "Predefined long-run static covariance (explicit fallback).",
    }


def acquire_asset_class_series(http_get, *, as_of=None, lookback_years: int = 10, benchmarks: dict | None = None) -> dict:
    """Fetch representative benchmark series per asset class via the Yahoo chart route.

    Returns ``{class: [rows]}`` (rows carry ``date``/``close``/``currency``) for the
    classes whose proxy resolves; unavailable classes are simply absent and reported.
    Reuses :func:`invest.brokers.market_data_acquire.fetch_series` (query1/query2 retry).
    """
    from datetime import date as _date  # local import

    from ..brokers.market_data_acquire import fetch_series  # local import

    as_of = as_of or _date.today()
    benchmarks = {**ASSET_CLASS_BENCHMARKS, **(benchmarks or {})}
    series_by_class = {}
    sources = {}
    for cls, symbol in benchmarks.items():
        if not symbol:
            sources[cls] = {"symbol": None, "status": "synthetic"}
            continue
        result = fetch_series(http_get, symbol, lookback_years=lookback_years, end=as_of)
        if result.get("status") == "ok" and result.get("dates"):
            rows = [{"date": d, "close": c, "currency": result.get("currency")} for d, c in zip(result["dates"], result["adj_close"], strict=False) if c is not None]
            series_by_class[cls] = rows
            sources[cls] = {"symbol": symbol, "status": "ok", "rows": len(rows), "currency": result.get("currency")}
        else:
            sources[cls] = {"symbol": symbol, "status": result.get("status", "error")}
    return {"series_by_class": series_by_class, "sources": sources}


def acquire_fx_levels(http_get, currencies, base_currency: str, *, as_of=None, lookback_years: int = 10) -> dict:
    """Fetch base-per-unit FX level maps (monthly) for the given currencies vs base."""
    from datetime import date as _date  # local import

    from ..brokers.market_data_acquire import fetch_series, yahoo_fx_symbol  # local import

    as_of = as_of or _date.today()
    fx = {}
    for currency in currencies:
        if not currency or currency.upper() == base_currency.upper():
            continue
        sym = yahoo_fx_symbol(currency, base_currency)
        result = fetch_series(http_get, sym, lookback_years=lookback_years, end=as_of)
        if result.get("status") == "ok" and result.get("dates"):
            fx[currency.upper()] = {d: (1.0 / v) for d, v in zip(result["dates"], result["adj_close"], strict=False) if v}
    return fx


def build_empirical_covariance(http_get, *, base_currency: str = "EUR", as_of=None, lookback_years: int = 10, method: str = "shrinkage", benchmarks: dict | None = None) -> dict:
    """Acquire benchmark proxies, convert to base currency, and estimate the covariance."""
    acq = acquire_asset_class_series(http_get, as_of=as_of, lookback_years=lookback_years, benchmarks=benchmarks)
    series_by_class = acq["series_by_class"]
    currencies = {str(rows[0].get("currency") or "").upper() for rows in series_by_class.values() if rows and rows[0].get("currency")}
    fx = acquire_fx_levels(http_get, currencies, base_currency, as_of=as_of, lookback_years=lookback_years)
    built = build_asset_class_returns(series_by_class, base_currency=base_currency, fx_by_currency=fx)
    estimate = estimate_asset_class_covariance(built["per_class_returns"], method=method)
    estimate["sources"] = acq["sources"]
    estimate["base_currency"] = base_currency
    return estimate
