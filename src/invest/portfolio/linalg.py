"""Shared pure linear-algebra helpers for portfolio calculations.

One canonical implementation of the small dense-matrix routines used across
allocation, covariance estimation and risk reporting. Stdlib-only and
deterministic; callers keep their own thresholds, tolerances and shaping.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence


def jacobi_eigen(
    matrix: Sequence[Sequence[float]],
    *,
    max_sweeps: int = 60,
    off_tol: float = 1e-10,
    off_squared: bool = False,
    want_vectors: bool = False,
) -> tuple[list[float], list[list[float]] | None]:
    """Eigenvalues (and optionally eigenvectors, as columns) of a symmetric matrix.

    Cyclic Jacobi rotations. ``off_tol`` bounds either the sum of absolute
    upper off-diagonals or, with ``off_squared``, their squared sum, matching
    the convergence tests of the callers this replaces.
    """
    n = len(matrix)
    a = [list(row) for row in matrix]
    vectors = [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)] if want_vectors else None
    for _sweep in range(max_sweeps):
        off = (
            sum(a[i][j] ** 2 for i in range(n) for j in range(n) if i != j)
            if off_squared
            else sum(abs(a[i][j]) for i in range(n) for j in range(i + 1, n))
        )
        if off < off_tol:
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
                if vectors is not None:
                    for k in range(n):
                        vkp, vkq = vectors[k][p], vectors[k][q]
                        vectors[k][p] = c * vkp - s * vkq
                        vectors[k][q] = s * vkp + c * vkq
    return [a[i][i] for i in range(n)], vectors


def dot(weights: Sequence[float], values: Sequence[float]) -> float:
    return sum(weights[i] * values[i] for i in range(len(weights)))


def weighted_sum(weights: Mapping[str, float], values: Mapping[str, float]) -> float:
    return sum(weights.get(k, 0.0) * values.get(k, 0.0) for k in weights)


def portfolio_variance(weights: Sequence[float], cov: Sequence[Sequence[float]]) -> float:
    n = len(weights)
    return sum(weights[i] * weights[j] * cov[i][j] for i in range(n) for j in range(n))


def portfolio_volatility(weights: Sequence[float], cov: Sequence[Sequence[float]]) -> float:
    return math.sqrt(max(0.0, portfolio_variance(weights, cov)))


def covariance_times_vector(cov: Sequence[Sequence[float]], weights: Sequence[float]) -> list[float]:
    return [sum(cov[i][j] * weights[j] for j in range(len(weights))) for i in range(len(cov))]


def fraction_of_variance_contributions(weights: Sequence[float], cov: Sequence[Sequence[float]]) -> list[float]:
    port_vol = portfolio_volatility(weights, cov)
    if port_vol <= 1e-12:
        return [0.0] * len(weights)
    sigma_iw = covariance_times_vector(cov, weights)
    return [weights[i] * (sigma_iw[i] / port_vol) / port_vol for i in range(len(weights))]


def covariance_from_volatilities(volatilities: Sequence[float], correlations: Sequence[Sequence[float]]) -> list[list[float]]:
    n = len(volatilities)
    return [[correlations[i][j] * volatilities[i] * volatilities[j] for j in range(n)] for i in range(n)]


def sum_of_squares(values: Iterable[float]) -> float:
    return sum(value * value for value in values)


def pearson_correlation(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    if len(xs) < 2:
        return None
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
    vx = sum((x - mx) ** 2 for x in xs)
    vy = sum((y - my) ** 2 for y in ys)
    return cov / math.sqrt(vx * vy) if vx > 0 and vy > 0 else None
