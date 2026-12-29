"""Shared numeric validation helpers for valuation models."""

from __future__ import annotations

import math

from ..errors import ModelValidationError


def finite_float(value, name: str) -> float:
    """Return a finite float or raise a model validation error."""
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ModelValidationError(f"{name} must be numeric") from exc
    if not math.isfinite(number):
        raise ModelValidationError(f"{name} must be finite")
    return number


def require_finite(*values, message: str, error_type=ModelValidationError) -> None:
    if any(not math.isfinite(value) for value in values):
        raise error_type(message)


def expand_path(
    values,
    horizon: int,
    name: str,
    *,
    error_type=ModelValidationError,
    check_finite: bool = False,
    scalarize_non_sequences: bool = False,
) -> list[float]:
    """Broadcast a scalar to ``horizon`` or require an exact-length path.

    ``scalarize_non_sequences`` treats any non-list/tuple input as a single
    scalar (specialized valuation models); otherwise only numeric scalars are
    broadcast and other iterables are expanded (forecast assumptions).
    """
    items = (
        (list(values) if isinstance(values, (list, tuple)) else [values])
        if scalarize_non_sequences
        else ([values] if isinstance(values, (int, float)) else list(values))
    )
    result = [float(item) for item in items]
    if check_finite and not result:
        raise error_type(f"{name} path cannot be empty")
    if check_finite:
        require_finite(*result, message=f"{name} contains non-finite value", error_type=error_type)
    if len(result) == 1:
        result *= horizon
    if len(result) != horizon:
        raise error_type(f"{name} path length {len(result)} does not match horizon {horizon}")
    return result


def equity_bridge(enterprise_value: float, claims: dict, *, include_preferred_stock: bool = True) -> float:
    """Bridge enterprise value to common equity, deducting preferred stock when requested."""
    equity = float(enterprise_value) + float(claims.get("excess_cash", 0.0)) + float(claims.get("nonoperating_assets", 0.0))
    equity -= float(claims.get("total_debt", 0.0))
    equity -= float(claims.get("leases", 0.0))
    equity -= float(claims.get("minority_interest", 0.0))
    if include_preferred_stock:
        equity -= float(claims.get("preferred_stock", 0.0))
    return equity - float(claims.get("other_claims", 0.0))
