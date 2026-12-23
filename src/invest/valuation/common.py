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
