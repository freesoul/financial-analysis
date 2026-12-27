"""Shared numeric formatting helpers for human-readable reports.

Every helper preserves the exact observable behaviour of the local
``_fmt``/``_pct`` variants it replaces: the conversion is a plain
``float(value)`` (so booleans and numeric strings format the same way they
always have), ``None`` and malformed-input handling is explicit via
``on_error``, and percent-points helpers never rescale the value while
ratio helpers use Python's ``%`` format spec (fraction -> percent).
"""

from __future__ import annotations

_ON_ERROR_MODES = ("str", "n/a", "raise")


def _fallback(value, on_error: str, exc: Exception) -> str:
    if on_error == "raise":
        raise exc
    if on_error == "n/a":
        return "n/a"
    if on_error == "str":
        return str(value)
    raise ValueError(f"unknown on_error mode: {on_error!r} (expected one of {_ON_ERROR_MODES})")


def format_number(value, digits: int = 2, suffix: str = "", *, on_error: str = "str") -> str:
    """Format ``value`` with thousands separators (``1234.5`` -> ``'1,234.50'``).

    ``None`` renders as ``'n/a'``. Malformed input follows ``on_error``:
    ``'str'`` (default) echoes ``str(value)``, ``'n/a'`` renders ``'n/a'``,
    and ``'raise'`` re-raises the conversion error.
    """
    if value is None:
        return "n/a"
    try:
        return f"{float(value):,.{digits}f}{suffix}"
    except (TypeError, ValueError) as exc:
        return _fallback(value, on_error, exc)


def format_percent_points(value, digits: int = 2, *, thousands: bool = True, on_error: str = "str") -> str:
    """Format an already-in-percent value (``12.345`` -> ``'12.35%'``, or ``'12.3%'`` at 1 digit).

    No rescaling is applied; callers pass percent points. ``None`` renders as
    ``'n/a'`` and malformed input follows ``on_error`` (see :func:`format_number`).
    """
    if value is None:
        return "n/a"
    try:
        if thousands:
            return f"{float(value):,.{digits}f}%"
        return f"{float(value):.{digits}f}%"
    except (TypeError, ValueError) as exc:
        return _fallback(value, on_error, exc)


def format_ratio_percent(value, digits: int = 1, *, on_error: str = "n/a") -> str:
    """Format a fraction as a percent (``0.05`` -> ``'5.0%'`` at 1 digit).

    Uses Python's ``%`` format spec, which multiplies by 100. Malformed input
    (including ``None``, which raises ``TypeError`` under ``float()``) follows
    ``on_error``; the default renders ``'n/a'``.
    """
    try:
        return f"{float(value):.{digits}%}"
    except (TypeError, ValueError) as exc:
        return _fallback(value, on_error, exc)
