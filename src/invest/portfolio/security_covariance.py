# pylint: disable=cell-var-from-loop,consider-using-enumerate,expression-not-assigned,import-outside-toplevel,line-too-long,missing-function-docstring,redefined-outer-name,too-many-arguments,too-many-branches,too-many-locals,too-many-return-statements,too-many-statements,unused-argument,use-maxsplit-arg
"""Milestone 7.3B-6 — empirical security-level covariance from market price history.

The portfolio risk engine already builds asset-class covariance and a point-in-time price
panel; this module extracts the same price series at security level so security-level
optimization can shrink a real covariance estimate instead of assuming independence.

Everything degrades honestly: a security without a usable series is reported as
``missing_series`` and never silently assigned zero variance/zero correlation.  The estimate is
annualised, regularised toward a diagonal target (Ledoit-Wolf style intensity) and returned with a
status so callers can widen expected-return uncertainty when the covariance is unreliable.
"""

from __future__ import annotations

import itertools
import math
from datetime import date

from .risk_market import _parse_date

DEFAULT_MIN_RETURNS = 24
DEFAULT_MAX_STALE_DAYS = 45


def _series_for_asset(market_data: dict, symbol: str | None, *, listing_id: str | None = None) -> list[dict]:
    """Resolve a price series for a position by listing id, symbol, or common ticker variants."""
    prices = (market_data or {}).get("prices") or {}
    if not prices:
        return []
    for key in (listing_id, symbol):
        if key and isinstance(prices.get(key), list):
            return prices[key]
    upper = str(symbol or "").upper()
    candidates = [upper, f"{upper}.US", f"{upper}.DE", f"{upper}.L"]
    for candidate in candidates:
        if candidate and isinstance(prices.get(candidate), list):
            return prices[candidate]
    for key, rows in prices.items():
        if isinstance(rows, list) and str(key).upper().split(".")[0] == upper:
            return rows
    return []


def _monthly_closes(rows: list[dict], as_of: date | None) -> dict[tuple[int, int], float]:
    """Month-end close per (year, month), ignoring points after the as-of cutoff."""
    last: dict[tuple[int, int], tuple[date, float]] = {}
    for row in rows:
        on_date = _parse_date(row.get("date"))
        close = row.get("close")
        try:
            close = float(close)
        except (TypeError, ValueError):
            continue
        if on_date is None or close <= 0:
            continue
        if as_of is not None and on_date > as_of:
            continue
        key = (on_date.year, on_date.month)
        if key not in last or on_date >= last[key][0]:
            last[key] = (on_date, close)
    return {key: value[1] for key, value in last.items()}


def _returns_from_monthly(closes: dict[tuple[int, int], float]) -> dict[tuple[int, int], float]:
    ordered = sorted(closes.items())
    returns = {}
    for (_prev_key, prev_value), (key, value) in itertools.pairwise(ordered):
        if prev_value > 0 and value > 0:
            returns[key] = value / prev_value - 1.0
    return returns


def build_security_covariance(
    market_data: dict,
    assets: list[dict],
    *,
    as_of: date | str | None = None,
    min_returns: int = DEFAULT_MIN_RETURNS,
    ridge: float = 1e-6,
) -> dict:
    """Annualised, shrunk security-level covariance matrix.

    ``assets`` is a list of ``{asset_id, symbol, listing_id}`` dicts.  The result includes the
    ordered asset ids, the covariance matrix, per-asset observation counts, a shrinkage intensity
    and a coverage report. Assets without enough common history are dropped from the matrix and
    reported as missing (callers keep them at their current weight or treat their risk separately).
    """
    as_of_date = _parse_date(as_of) if isinstance(as_of, str) else as_of
    per_asset_returns: dict[str, dict[tuple[int, int], float]] = {}
    per_asset_status: dict[str, dict] = {}
    for asset in assets:
        asset_id = str(asset.get("asset_id"))
        rows = _series_for_asset(market_data, asset.get("symbol"), listing_id=asset.get("listing_id"))
        monthly = _monthly_closes(rows, as_of_date)
        rets = _returns_from_monthly(monthly)
        per_asset_returns[asset_id] = rets
        per_asset_status[asset_id] = {"observations": len(rets), "price_points": len(monthly), "rows": len(rows)}
    # Intersection of months with all assets having a return (pairwise would be more generous,
    # but a common window keeps the matrix PSD and comparable).
    usable = [aid for aid, rets in per_asset_returns.items() if len(rets) >= min_returns]
    missing = [aid for aid in per_asset_returns if aid not in usable]
    if len(usable) < 2:
        return {
            "status": "insufficient",
            "reason": "fewer than two securities with enough monthly returns",
            "asset_order": [],
            "covariance": [],
            "asset_status": per_asset_status,
            "missing_assets": missing,
            "n_observations": 0,
            "shrinkage": None,
        }
    common_months = set(per_asset_returns[usable[0]].keys())
    for aid in usable[1:]:
        common_months &= set(per_asset_returns[aid].keys())
    ordered_months = sorted(common_months)
    n_obs = len(ordered_months)
    if n_obs < max(3, min_returns // 2):
        return {
            "status": "insufficient",
            "reason": f"only {n_obs} common monthly returns",
            "asset_order": usable,
            "covariance": [],
            "asset_status": per_asset_status,
            "missing_assets": missing,
            "n_observations": n_obs,
            "shrinkage": None,
        }
    k = len(usable)
    series = [[per_asset_returns[aid][m] for m in ordered_months] for aid in usable]
    means = [sum(s) / n_obs for s in series]
    sample_cov = [[0.0] * k for _ in range(k)]
    for i in range(k):
        for j in range(i, k):
            cov = sum((series[i][t] - means[i]) * (series[j][t] - means[j]) for t in range(n_obs)) / (n_obs - 1)
            sample_cov[i][j] = sample_cov[j][i] = cov * 12.0  # annualise monthly covariance
    # Shrink toward the diagonal (variances preserved, off-diagonals scaled to zero). The
    # intensity grows when the sample is small relative to the number of assets.
    target = [[sample_cov[i][i] if i == j else 0.0 for j in range(k)] for i in range(k)]
    intensity = min(0.9, max(0.1, k / max(n_obs, 1)))
    shrunk = [[(1.0 - intensity) * sample_cov[i][j] + intensity * target[i][j] for j in range(k)] for i in range(k)]
    for i in range(k):
        shrunk[i][i] = max(shrunk[i][i], ridge)
    psd_ok, min_eigen = _psd_check(shrunk)
    corr = _correlation(shrunk, k)
    return {
        "status": "ok" if n_obs >= min_returns else "limited",
        "asset_order": usable,
        "covariance": shrunk,
        "sample_covariance": sample_cov,
        "shrinkage": intensity,
        "n_observations": n_obs,
        "asset_status": per_asset_status,
        "missing_assets": missing,
        "psd": psd_ok,
        "min_eigenvalue": min_eigen,
        "correlation_extremes": _correlation_extremes(corr, usable),
        "basis": "monthly_security_returns_annualised_shrunk_to_diagonal",
        "note": "Securities without enough common monthly history are excluded from the matrix and reported as missing; they are never treated as zero-volatility or perfectly uncorrelated.",
    }


def _correlation(cov: list[list[float]], k: int) -> list[list[float]]:
    vols = [math.sqrt(max(cov[i][i], 0.0)) for i in range(k)]
    corr = [[0.0] * k for _ in range(k)]
    for i in range(k):
        for j in range(k):
            denom = vols[i] * vols[j]
            corr[i][j] = cov[i][j] / denom if denom > 1e-12 else (1.0 if i == j else 0.0)
    return corr


def _correlation_extremes(corr: list[list[float]], order: list[str]) -> list[dict]:
    pairs = []
    for i in range(len(order)):
        for j in range(i + 1, len(order)):
            pairs.append({"a": order[i], "b": order[j], "correlation": round(corr[i][j], 4)})
    pairs.sort(key=lambda row: row["correlation"], reverse=True)
    return pairs[:5] + pairs[-3:]


def _psd_check(matrix: list[list[float]]) -> tuple[bool, float | None]:
    """Power-iteration estimate of the minimum eigenvalue (PSD check without numpy)."""
    k = len(matrix)
    scale = max((matrix[i][i] for i in range(k)), default=1.0) or 1.0
    shifted = [[matrix[i][j] - (scale if i == j else 0.0) for j in range(k)] for i in range(k)]
    vector = [1.0 / math.sqrt(k)] * k
    eig = 0.0
    for _ in range(200):
        product = [sum(shifted[i][j] * vector[j] for j in range(k)) for i in range(k)]
        norm = math.sqrt(sum(v * v for v in product)) or 1.0
        vector = [v / norm for v in product]
        eig = sum(vector[i] * sum(shifted[i][j] * vector[j] for j in range(k)) for i in range(k))
    return (eig + scale) >= -1e-6 * scale, eig + scale


def covariance_for_assets(result: dict, asset_order: list[str], default_variance: float) -> dict:
    """Map a partial covariance result onto a full deterministic asset order.

    Same-order assets use the estimated covariance; any pair missing from the matrix falls back to
    ``default_variance`` on the diagonal and zero correlation, so the result stays PSD and the
    substitution is disclosed by the caller.
    """
    est_order = result.get("asset_order") or []
    index = {aid: pos for pos, aid in enumerate(est_order)}
    cov = result.get("covariance") or []
    n = len(asset_order)
    matrix = [[0.0] * n for _ in range(n)]
    substituted = []
    for i, a in enumerate(asset_order):
        for j, b in enumerate(asset_order):
            if i == j:
                matrix[i][j] = cov[index[a]][index[a]] if a in index else default_variance
                if a not in index:
                    substituted.append(a)
            elif a in index and b in index:
                matrix[i][j] = cov[index[a]][index[b]]
            else:
                matrix[i][j] = 0.0
    return {
        "asset_order": list(asset_order),
        "covariance": matrix,
        "substituted_assets": sorted(set(substituted)),
        "estimated_assets": [aid for aid in asset_order if aid in index],
        "status": result.get("status"),
    }


__all__ = [
    "DEFAULT_MAX_STALE_DAYS",
    "DEFAULT_MIN_RETURNS",
    "build_security_covariance",
    "covariance_for_assets",
]
