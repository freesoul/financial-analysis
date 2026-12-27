"""Shared numeric and currency validation for broker snapshot normalizers.

The two numeric contracts are intentionally distinct and preserved exactly:

* ``strict_number`` accepts only finite ``int``/``float`` values (rejecting
  booleans and strings), matching the Gateway and eToro JSON payloads.
* ``text_number`` parses the Flex XML text form (``float(str(value))`` with
  thousands separators stripped), matching Activity Flex attributes.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from typing import Any


def strict_number(value: Any, *, optional: bool = False, invalid: Callable[[], Any]) -> float | None:
    """Return a finite float for strict int/float input, else call ``invalid``.

    ``None`` is returned only when ``optional`` is set; every other invalid
    value (including booleans, strings and non-finite numbers) fails closed
    via ``invalid``.
    """
    if value is None and optional:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        invalid()
    return float(value)


def text_number(value: Any, *, optional: bool = False, invalid: Callable[[], Any]) -> float | None:
    """Return a finite float parsed from Flex text form, else call ``invalid``.

    Commas are stripped before parsing. ``None`` is returned only when
    ``optional`` is set.
    """
    if value is None and optional:
        return None
    if isinstance(value, bool):
        invalid()
    try:
        result = float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        invalid()
    if not math.isfinite(result):
        invalid()
    return result


def parse_currency(value: Any, *, invalid: Callable[[], Any]) -> str:
    """Return the uppercased three-letter currency code, else call ``invalid``."""
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z]{3}", value):
        invalid()
    return value.upper()
