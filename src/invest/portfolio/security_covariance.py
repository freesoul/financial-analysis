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

from .risk_market import _asset_return_panel, _parse_date, correlation_and_diversification_analysis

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


def _latest_price_date(market_data: dict) -> date | None:
    latest = None
    for rows in (market_data.get("prices") or {}).values():
        for row in rows or []:
            parsed = _parse_date(row.get("date"))
            if parsed and (latest is None or parsed > latest):
                latest = parsed
    return latest


def build_security_covariance(
    computed: dict,
    market_data: dict,
    assets: list[dict] | None = None,
    *,
    as_of: date | str | None = None,
    min_returns: int = DEFAULT_MIN_RETURNS,
    ridge: float = 1e-6,
    proxy_correlation: float | None = None,
    config: dict | None = None,
) -> dict:
    """Security-level annualised covariance via the shared portfolio risk engine.

    Delegates to the canonical 7.1.3 pairwise engine (``risk_market``), which builds a
    corporate-action- and FX-aware return panel, uses pairwise complete-case alignment (a short
    history does not truncate the whole portfolio), shrinks toward the sample average correlation,
    and enforces PSD.  This replaces the earlier median-/common-window variant that collapsed to a
    handful of observations.

    ``assets`` (optional) restricts the covariance to a subset of positions; by default every
    position in ``computed`` is included.  Securities the engine cannot estimate (too little
    overlap) are returned in ``missing_assets`` with a conservative proxy correlation so they are
    never treated as zero-volatility or perfectly uncorrelated (see
    :func:`covariance_for_assets`).
    """
    as_of_date = _parse_date(as_of) if isinstance(as_of, str) else as_of
    if as_of_date is None:
        as_of_date = _latest_price_date(market_data or {})
    engine_config = {
        "data_frequency": "monthly",
        "periods_per_year": 12,
        "max_stale_days": DEFAULT_MAX_STALE_DAYS,
        "covariance_min_observations": int(min_returns),
        **(config or {}),
    }
    panel = _asset_return_panel(computed, market_data or {}, as_of_date, engine_config)
    returns = panel.get("returns") or {}
    weights = panel.get("weights") or {}
    allowed = None
    if assets is not None:
        allowed = {str(a.get("asset_id")) for a in assets}
        weights = {aid: w for aid, w in weights.items() if aid in allowed}
    # Zero-weight assets are excluded by the engine; give the optimiser a floor weight so every
    # requested security is attempted (its own covariance is what we need, not the portfolio risk).
    attempt_weights = {aid: max(float(w), 1e-9) for aid, w in weights.items() if w >= 0}
    analysis = correlation_and_diversification_analysis(
        returns,
        attempt_weights,
        dates=panel.get("dates"),
        min_observations=max(2, int(min_returns)),
        shrinkage_min_observations=max(2, int(min_returns)),
        periods_per_year=12,
        min_coverage_fraction=0.5,
    )
    stabilized = analysis.get("stabilized_covariance") or {}
    est_order = list(stabilized.get("asset_ids") or [])
    periods_per_year = int(panel.get("periods_per_year") or 12)
    # Covariance integrity filter: an extreme periodic return almost always signals an unadjusted
    # corporate action (split/merger) or a bad tick, which produces an absurd sample variance and
    # would swamp portfolio risk. Such securities (and those with implausible variance) are dropped
    # from the estimated matrix and reported as missing so they receive a conservative proxy instead.
    # The shared risk engine returns covariance in PERIODIC (monthly) units and separately reports
    # portfolio_volatility_periodic / portfolio_volatility_annualized. Every consumer of the
    # security covariance (counterfactual portfolio volatility, optimizer, risk contributions) works
    # in annual units alongside annual expected returns, so annualize once at this boundary:
    # periodic variance * periods_per_year (periods_per_year == 12 for monthly observations).
    sample_cov = [[float(v) * periods_per_year for v in row] for row in (stabilized.get("sample_covariance") or [])]
    stabilized_cov = [[float(v) * periods_per_year for v in row] for row in (stabilized.get("stabilized_covariance") or [])]
    rejected_integrity = _integrity_rejections(est_order, panel.get("returns") or {}, {"stabilized_covariance": stabilized_cov})
    if rejected_integrity:
        keep = [i for i, aid in enumerate(est_order) if aid not in rejected_integrity]
        est_order = [est_order[i] for i in keep]
        sample_cov = [[sample_cov[i][j] for j in keep] for i in keep]
        stabilized_cov = [[stabilized_cov[i][j] for j in keep] for i in keep]
    requested = list(attempt_weights)
    missing = [aid for aid in requested if aid not in est_order]
    asset_status = {}
    for aid in requested:
        obs = (analysis.get("asset_observed_observations") or {}).get(aid)
        asset_status[aid] = {"observations": obs, "estimated": aid in est_order, "integrity_rejected": aid in rejected_integrity}
    if not est_order:
        return {
            "status": "insufficient",
            "reason": analysis.get("status") or "no covariance estimable",
            "asset_order": [],
            "covariance": [],
            "asset_status": asset_status,
            "missing_assets": missing,
            "n_observations": analysis.get("n_obs"),
            "shrinkage": stabilized.get("shrinkage_intensity"),
            "annualized": True,
            "periods_per_year": periods_per_year,
            "engine_status": analysis.get("status"),
            "note": "No security-level covariance could be estimated; optimisation must fall back to proxies documented by the caller.",
        }
    corr = analysis.get("correlation_matrix") or []
    return {
        "status": "ok" if analysis.get("status") == "ok" and not missing else ("limited" if analysis.get("status") in {"ok", "insufficient_observations"} else "insufficient"),
        "asset_order": est_order,
        "covariance": stabilized_cov,
        "sample_covariance": sample_cov,
        "shrinkage": stabilized.get("shrinkage_intensity"),
        "n_observations": analysis.get("n_obs"),
        "asset_status": asset_status,
        "missing_assets": missing,
        "psd": _psd_check(stabilized_cov)[0] if stabilized_cov else False,
        "min_eigenvalue": _psd_check(stabilized_cov)[1] if stabilized_cov else None,
        "integrity_rejected": sorted(rejected_integrity),
        "correlation_matrix": corr,
        "correlation_extremes": _correlation_extremes_from_matrix(corr, est_order),
        "effective_observation_definition": analysis.get("effective_observation_definition"),
        "observation_range": analysis.get("observation_range"),
        "coverage_after_covariance_exclusions": analysis.get("coverage_after_covariance_exclusions"),
        "engine_status": analysis.get("status"),
        "basis": "pairwise_complete_case_fx_aware_constant_correlation_shrinkage",
        "annualized": True,
        "periods_per_year": periods_per_year,
        "proxy_correlation": proxy_correlation,
        "note": (
            "Security-level covariance is estimated by the shared 7.1.3 pairwise engine (FX-aware return "
            "panel, pairwise overlap, constant-correlation shrinkage, PSD). Securities without enough overlap "
            "are reported missing and receive a conservative proxy correlation downstream, never zero correlation."
        ),
    }


def _integrity_rejections(est_order: list[str], returns: dict[str, list], stabilized: dict, *, max_abs_return: float = 3.0, max_variance: float = 6.0) -> set[str]:
    """Flag securities whose return series or variance is implausible (corporate action / bad tick).

    ``max_abs_return``: a single monthly return beyond +/-300% is almost always an unadjusted split or a
    data error.  ``max_variance``: an annual variance above 600% (vol > ~245%) is not credible for a
    listed equity and would dominate portfolio risk.
    """
    rejected = set()
    cov = stabilized.get("stabilized_covariance") or []
    for i, aid in enumerate(est_order):
        series = [r for r in (returns.get(aid) or []) if r is not None]
        if any(abs(r) > max_abs_return for r in series):
            rejected.add(aid)
            continue
        if cov and i < len(cov) and cov[i][i] > max_variance:
            rejected.add(aid)
    return rejected


def _correlation(cov: list[list[float]], k: int) -> list[list[float]]:
    vols = [math.sqrt(max(cov[i][i], 0.0)) for i in range(k)]
    corr = [[0.0] * k for _ in range(k)]
    for i in range(k):
        for j in range(k):
            denom = vols[i] * vols[j]
            corr[i][j] = cov[i][j] / denom if denom > 1e-12 else (1.0 if i == j else 0.0)
    return corr


def _correlation_extremes_from_matrix(corr: list[list[float]], order: list[str]) -> list[dict]:
    return _correlation_extremes(corr, order)


def _correlation_extremes(corr: list[list[float]], order: list[str]) -> list[dict]:
    pairs = []
    for i in range(len(order)):
        for j in range(i + 1, len(order)):
            value = corr[i][j]
            if value is None:
                continue
            pairs.append({"a": order[i], "b": order[j], "correlation": round(value, 4)})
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


def covariance_for_assets(
    result: dict,
    asset_order: list[str],
    default_variance: float,
    *,
    proxy_correlation: float | None = None,
    proxy_variance: float | None = None,
) -> dict:
    """Map a partial covariance result onto a full deterministic asset order with conservative proxies.

    Estimated pairs use the engine covariance.  A security missing from the estimate receives
    ``proxy_variance`` (default = the average estimated variance, so it carries realistic risk) and a
    conservative *proxy correlation* with every other asset — default the average absolute sample
    correlation of the estimated matrix (so unknown securities are assumed to co-move with the book,
    NOT independent).  This avoids the artificial diversification of zero correlation while keeping
    the matrix PSD.  The substitution is reported explicitly.
    """
    est_order = list(result.get("asset_order") or [])
    index = {aid: pos for pos, aid in enumerate(est_order)}
    cov = result.get("covariance") or []
    n = len(asset_order)
    # Resolve proxy variance and correlation from the estimated block.
    est_vars = [cov[index[a]][index[a]] for a in est_order if index.get(a) is not None and cov]
    avg_var = (sum(est_vars) / len(est_vars)) if est_vars else default_variance
    pv = proxy_variance if proxy_variance is not None else avg_var
    if proxy_correlation is None:
        proxy_correlation = _average_abs_correlation(cov, est_order)
    pc = max(0.0, min(1.0, float(proxy_correlation)))
    matrix = [[0.0] * n for _ in range(n)]
    substituted = []
    for i, a in enumerate(asset_order):
        for j, b in enumerate(asset_order):
            if i == j:
                matrix[i][j] = cov[index[a]][index[a]] if a in index else pv
                if a not in index:
                    substituted.append(a)
            elif a in index and b in index:
                matrix[i][j] = cov[index[a]][index[b]]
            else:
                var_a = cov[index[a]][index[a]] if a in index else pv
                var_b = cov[index[b]][index[b]] if b in index else pv
                matrix[i][j] = pc * math.sqrt(max(var_a, 0.0) * max(var_b, 0.0))
    psd_ok, min_eig = _psd_check(matrix)
    return {
        "asset_order": list(asset_order),
        "covariance": matrix,
        "substituted_assets": sorted(set(substituted)),
        "estimated_assets": [aid for aid in asset_order if aid in index],
        "proxy_correlation": pc,
        "proxy_variance": pv,
        "psd": psd_ok,
        "min_eigenvalue": min_eig,
        "status": result.get("status"),
        "note": (
            "Estimated pairs use the shared engine covariance; securities without enough overlap receive a conservative proxy variance and average-absolute proxy correlation (never zero correlation)."
        ),
    }


def _average_abs_correlation(cov: list[list[float]], order: list[str]) -> float:
    """Average absolute sample correlation across estimated pairs (proxy for unknown securities)."""
    n = len(order)
    if n < 2 or not cov:
        return 0.5
    total = 0.0
    count = 0
    for i in range(n):
        for j in range(i + 1, n):
            denom = math.sqrt(max(cov[i][i], 0.0) * max(cov[j][j], 0.0))
            if denom > 1e-15:
                total += abs(cov[i][j] / denom)
                count += 1
    return (total / count) if count else 0.5


# --------------------------------------------------------------------------------------
# Correlation stress (higher-correlation stress test)
# --------------------------------------------------------------------------------------
def correlation_fingerprint(covariance_model: dict) -> str:
    """Stable fingerprint of an asset order + covariance matrix (for reproducibility/traceability)."""
    order = covariance_model.get("asset_order") or []
    matrix = covariance_model.get("covariance") or []
    payload = order + [[round(float(v), 10) for v in row] for row in matrix]
    import hashlib  # pylint: disable=import-outside-toplevel

    return hashlib.sha256(repr(payload).encode("utf-8")).hexdigest()[:16]


def stress_covariance(covariance_model: dict, *, floor_correlation: float = 0.75) -> dict:
    """Stress the correlation structure by raising every off-diagonal correlation to at least
    ``floor_correlation`` while preserving individual volatilities. This models 'correlations go to
    one in a crisis'. The stressed matrix is re-PSD-validated (nearest PSD via eigenvalue clipping)
    and fingerprinted so the exact matrix that reached the risk calculation is traceable.

    Increased positive correlation at unchanged weights and unchanged individual volatilities must
    increase portfolio volatility; a controlled test asserts this.
    """
    order = list(covariance_model.get("asset_order") or [])
    matrix = covariance_model.get("covariance") or []
    n = len(order)
    if n < 2 or len(matrix) != n:
        return {**covariance_model, "stressed": False, "reason": "too_few_assets", "fingerprint": correlation_fingerprint(covariance_model)}
    vols = [math.sqrt(max(matrix[i][i], 0.0)) for i in range(n)]
    stressed = [[0.0] * n for _ in range(n)]
    changed = 0
    for i in range(n):
        for j in range(n):
            if i == j:
                stressed[i][j] = max(matrix[i][i], 1e-12)
            else:
                rho = matrix[i][j] / (vols[i] * vols[j]) if vols[i] > 0 and vols[j] > 0 else 0.0
                new_rho = max(rho, floor_correlation)  # raise every off-diagonal correlation to the floor
                if new_rho > rho + 1e-9:
                    changed += 1
                stressed[i][j] = new_rho * vols[i] * vols[j]
    stressed = _nearest_psd(stressed)
    original_fp = correlation_fingerprint(covariance_model)
    stressed_fp = correlation_fingerprint({"asset_order": order, "covariance": stressed})
    return {
        **covariance_model,
        "covariance": stressed,
        "original_fingerprint": original_fp,
        "fingerprint": stressed_fp,
        "stressed": True,
        "floor_correlation": floor_correlation,
        "changed_pairs": changed // 2,
        "psd": _psd_check(stressed)[0],
        "note": "correlation stressed to a floor while preserving individual volatilities; PSD-enforced",
    }


def _nearest_psd(matrix: list[list[float]], *, iterations: int = 60) -> list[list[float]]:
    """Approximate nearest PSD by symmetric-eigenvalue clipping (Jacobi rotations)."""
    n = len(matrix)
    a = [row[:] for row in matrix]
    # Jacobi eigenvalues/eigenvectors.
    v = [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]
    for _sweep in range(iterations):
        off = sum(a[i][j] ** 2 for i in range(n) for j in range(n) if i != j)
        if off < 1e-18:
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
                    akp = a[k][p]
                    akq = a[k][q]
                    a[k][p] = c * akp - s * akq
                    a[k][q] = s * akp + c * akq
                for k in range(n):
                    apk = a[p][k]
                    aqk = a[q][k]
                    a[p][k] = c * apk - s * aqk
                    a[q][k] = s * apk + c * aqk
                for k in range(n):
                    vkp = v[k][p]
                    vkq = v[k][q]
                    v[k][p] = c * vkp - s * vkq
                    v[k][q] = s * vkp + c * vkq
    eig = [a[i][i] for i in range(n)]
    clips = [max(e, 0.0) for e in eig]
    out = [[sum(v[i][k] * clips[k] * v[j][k] for k in range(n)) for j in range(n)] for i in range(n)]
    for i in range(n):
        out[i][i] = max(out[i][i], 1e-12)
    return out


__all__ = [
    "DEFAULT_MAX_STALE_DAYS",
    "DEFAULT_MIN_RETURNS",
    "build_security_covariance",
    "correlation_fingerprint",
    "covariance_for_assets",
    "stress_covariance",
]
