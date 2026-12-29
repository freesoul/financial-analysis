"""Shared numeric and currency validation for broker snapshot normalizers.

The two numeric contracts are intentionally distinct and preserved exactly:

* ``strict_number`` accepts only finite ``int``/``float`` values (rejecting
  booleans and strings), matching the Gateway and eToro JSON payloads.
* ``text_number`` parses the Flex XML text form (``float(str(value))`` with
  thousands separators stripped), matching Activity Flex attributes.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Callable
from datetime import datetime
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


def account_hash(account_id: str) -> str:
    """Return the stable 16-hex-char account hash used in broker record ids."""
    return hashlib.sha256(account_id.encode()).hexdigest()[:16]


def cash_row(account_id, cash_id, currency, *, settled_amount, unsettled_amount=0.0, unclassified_amount=0.0, metadata) -> dict:
    """Build one normalized cash row (reserved/locked amounts are always zero)."""
    return {
        "account_id": account_id,
        "cash_id": cash_id,
        "currency": currency,
        "settled_amount": settled_amount,
        "unsettled_amount": unsettled_amount,
        "unclassified_amount": unclassified_amount,
        "reserved_amount": 0.0,
        "locked_amount": 0.0,
        "metadata": metadata,
    }


def tz_aware_datetime(value: Any, *, invalid: Callable[[], Any]) -> datetime:
    """Parse an ISO-8601 timestamp requiring an explicit UTC offset, else call ``invalid``."""
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        invalid()
    if parsed.utcoffset() is None:
        invalid()
    return parsed


def stamp_batch(result: dict, *, fetched_at, imported_at, digest, import_id, parser_version, row_count, pending_orders_complete=False, extra: dict | None = None) -> dict:
    """Apply the shared explicit-statement snapshot stamp to a broker batch."""
    result.update(
        complete=True,
        pending_orders_complete=pending_orders_complete,
        statement_date_source="explicit",
        fetched_at=fetched_at,
        imported_at=imported_at,
        source_sha256=digest,
        import_id=import_id,
        parser_version=parser_version,
        row_count=row_count,
    )
    if extra:
        result.update(extra)
    return result


def add_positions(result: dict, rows, *, invalid: Callable[[], Any], parse_row: Callable[[Any, int], tuple]) -> dict:
    """Register instrument/listing/lot rows, failing on a duplicate instrument id."""
    seen = set()
    for index, row in enumerate(rows):
        instrument, listing, lot = parse_row(row, index)
        if instrument["instrument_id"] in seen:
            invalid()
        seen.add(instrument["instrument_id"])
        result["instruments"][instrument["instrument_id"]] = instrument
        if listing["listing_id"]:
            result["listings"][listing["listing_id"]] = listing
        result["lots"].append(lot)
    return result
