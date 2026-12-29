"""Shared scalar, date and URL coercion helpers used across packages."""

from __future__ import annotations

import math
import re
import statistics
import urllib.parse
from collections.abc import Iterable, Sequence
from datetime import UTC, date, datetime
from typing import Any

_TRACKING_QUERY_KEYS = frozenset({"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "fbclid", "gclid"})


def to_float(value: Any, default: float | None = None) -> float | None:
    """Return a finite float for numeric input, ignoring booleans and non-finite values."""
    if value is None or isinstance(value, bool):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def strict_float(value: Any) -> float | None:
    """Return a finite float for int/float input only, rejecting bools and strings."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def non_negative_float(value: Any, *, strict: bool = False, precision: int = 6) -> float | None:
    """Return a rounded finite non-negative float for ``value``, else None.

    With ``strict=True`` only int/float input is accepted (via ``strict_float``);
    otherwise numeric strings are tolerated (via ``to_float``). Booleans, NaN and
    infinities are always rejected.
    """
    number = strict_float(value) if strict else to_float(value)
    if number is None or number < 0:
        return None
    return round(number, precision)


def as_text(value: Any) -> str:
    """Return a stripped string, mapping None to an empty string."""
    return "" if value is None else str(value).strip()


def as_text_or_empty(value: Any) -> str:
    """Return stripped text for truthy values, mapping falsy values (None, 0, False) to ''."""
    return str(value or "").strip()


def float_or_default(value: Any, default: float | None = None) -> float | None:
    """Convert non-None input with float(), using default only for None; malformed input raises."""
    return default if value is None else float(value)


def optional_text(value: Any) -> str | None:
    """Return a stripped non-empty string or None."""
    rendered = as_text(value)
    return rendered or None


def parse_date(value: Any) -> date | None:
    """Parse an ISO date/datetime prefix leniently, returning None on failure."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def require_date(value: Any) -> date:
    """Parse an ISO date, raising ValueError when it is not a valid calendar date."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def clean_date(value: Any) -> date | None:
    """Parse ISO date/datetime leniently (``T`` strings as datetimes), else None."""
    if not value:
        return None
    text = str(value).strip()
    try:
        if "T" in text:
            return datetime.fromisoformat(text).date()
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def utc_as_of_date(value: Any) -> date:
    """Return the UTC calendar date for an as-of value, defaulting to today (UTC)."""
    if isinstance(value, datetime):
        return value.astimezone(UTC).date()
    if isinstance(value, date):
        return value
    return clean_date(value) or datetime.now(UTC).date()


def utc_as_of_datetime(value: Any) -> datetime:
    """Return an aware UTC datetime for an as-of value (midnight UTC for dates)."""
    if isinstance(value, datetime):
        return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
    parsed = clean_date(value) or datetime.now(UTC).date()
    return datetime(parsed.year, parsed.month, parsed.day, tzinfo=UTC)


def parse_number_text(value: Any, *, accounting: bool = False, require_digit: bool = False) -> float | None:
    """Parse a float from numeric/text input (commas stripped), else None."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if accounting:
        text = text.replace(",", "").replace("$", "").replace("%", "").replace("(", "-").replace(")", "").replace("—", "")
    else:
        text = text.replace(",", "")
        if not text or text.lower() in {"none", "null", "n/a", "-"}:
            return None
    if require_digit and not re.search(r"\d", text):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def clamp(value: float, low: float, high: float) -> float:
    """Clamp a numeric value into the closed interval [low, high]."""
    return max(low, min(high, value))


def clamp01(value: float) -> float:
    """Clamp a numeric value into [0, 1]."""
    return clamp(float(value), 0.0, 1.0)


def safe_divide(
    numerator: Any,
    denominator: Any,
    default: float | None = None,
    *,
    allow_zero_denominator: bool = False,
) -> float | None:
    """Divide finite numeric inputs, returning ``default`` when missing or undefined."""
    num = to_float(numerator)
    den = to_float(denominator)
    if num is None or den is None:
        return default
    if den == 0:
        return 0.0 if allow_zero_denominator else default
    result = num / den
    return result if math.isfinite(result) else default


def finite_values(values: Iterable[Any]) -> list[float]:
    """Return the finite numeric values among ``values`` as floats."""
    return [number for value in values if (number := to_float(value)) is not None]


def mean(values: Iterable[Any]) -> float | None:
    """Return the arithmetic mean of finite numeric values, or None when none are present."""
    clean = finite_values(values)
    return sum(clean) / len(clean) if clean else None


def median(values: Iterable[Any]) -> float | None:
    """Return the median of finite numeric values, or None when none are present."""
    clean = sorted(finite_values(values))
    return float(statistics.median(clean)) if clean else None


def linear_percentile(sorted_values: Sequence[float], fraction: float) -> float | None:
    """Return the linearly interpolated percentile of a pre-sorted sequence."""
    if not sorted_values:
        return None
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    position = (len(sorted_values) - 1) * fraction
    low = math.floor(position)
    high = math.ceil(position)
    if low == high:
        return float(sorted_values[low])
    weight = position - low
    return float(sorted_values[low]) * (1.0 - weight) + float(sorted_values[high]) * weight


def canonical_url(url: str | None) -> str | None:
    """Normalize an absolute URL: lowercase scheme/host, strip tracking params, sort query."""
    if not url:
        return None
    try:
        parts = urllib.parse.urlsplit(str(url).strip())
    except ValueError:
        return None
    if not parts.scheme or not parts.netloc:
        return None
    query_pairs = [
        (key, value)
        for key, value in urllib.parse.parse_qsl(parts.query, keep_blank_values=False)
        if key.lower() not in _TRACKING_QUERY_KEYS
    ]
    query = urllib.parse.urlencode(sorted(query_pairs))
    return urllib.parse.urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/") or "/", query, ""))
