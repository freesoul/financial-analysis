"""Shared deterministic helpers used by multiple analysis modules.

Only generic, behaviour-preserving utilities belong here. Domain rules and lookup
tables live in ``data/**/*.json``; this module keeps the small amount of logic needed
to evaluate them without duplicating the same helper in each analysis module.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, TypeVar

from ..coercion import parse_date

T = TypeVar("T")

_HTML_SCRIPT_STYLE_RE = re.compile(r"(?is)<(script|style)[^>]*>.*?</\1>")
_HTML_BLOCK_BREAK_RE = re.compile(r"(?is)<(?:br|/p|/div|/tr|/li|/h[1-6])[^>]*>")
_HTML_TAG_RE = re.compile(r"(?s)<[^>]+>")
_INLINE_SPACE_RE = re.compile(r"[ \t\r\f\v]+")
_BLANK_LINES_RE = re.compile(r"\n\s*\n+")


def containment(left: set[str], right: set[str]) -> float:
    """Return the overlap coefficient of two token sets (0 when either is empty)."""
    if not left or not right:
        return 0.0
    return len(left & right) / min(len(left), len(right))


def jaccard(left: set[str], right: set[str]) -> float:
    """Return the Jaccard similarity of two token sets (0 when either is empty)."""
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def values_close(
    left: Any,
    right: Any,
    *,
    abs_tol: float = 0.001,
    rel_tol: float = 0.01,
    floor: float = 0.0,
) -> bool:
    """Return True when two present numeric values agree within absolute/relative tolerance."""
    if left is None or right is None:
        return False
    left_value = float(left)
    right_value = float(right)
    return abs(left_value - right_value) <= max(abs_tol, rel_tol * max(abs(left_value), abs(right_value), floor))


def dedupe(items: Iterable[str]) -> list[str]:
    """Return unique non-empty strings preserving first-seen order."""
    return list(dict.fromkeys(item for item in items if item))


def evidence_ids(
    *sources: Any,
    sort: bool = False,
    limit: int | None = None,
    keys: tuple[str, ...] = ("evidence_id", "source_evidence_id"),
    dedupe_ids: bool = True,
    strip: bool = False,
    strings_only: bool = False,
    include_falsy: bool = False,
) -> list[str]:
    """Collect ids from str/dict-row/list sources, first-seen order (see kwargs)."""
    found: list[str] = []
    for source in sources:
        if source is None or (not include_falsy and not source):
            continue
        items = [source] if isinstance(source, (str, dict)) or not isinstance(source, (list, tuple, set)) else source
        for item in items:
            if isinstance(item, dict) and keys:
                value = next((item.get(key) for key in keys if item.get(key)), None)
                if value is not None:
                    found.append(str(value))
            elif strings_only and not isinstance(item, str):
                continue
            elif item or include_falsy:
                text = str(item).strip() if strip else str(item)
                if text or not strip:
                    found.append(text)
    result = dedupe(found) if dedupe_ids else found
    if sort:
        result = sorted(result)
    return result[:limit] if limit is not None else result


def hashed_evidence_id(*parts: Any) -> str:
    """Return a deterministic ``equ-`` evidence id from the joined parts."""
    digest = hashlib.sha256("|".join(str(part) for part in parts).encode("utf-8")).hexdigest()[:16]
    return f"equ-{digest}"


def plain_text(raw: str) -> str:
    """Convert filing HTML/XHTML into compact newline-separated plain text."""
    text = _HTML_SCRIPT_STYLE_RE.sub(" ", raw)
    text = _HTML_BLOCK_BREAK_RE.sub("\n", text)
    text = _HTML_TAG_RE.sub(" ", text)
    text = text.replace("&nbsp;", " ").replace("\xa0", " ").replace("&amp;", "&").replace("&#8217;", "'").replace("&quot;", '"')
    text = _INLINE_SPACE_RE.sub(" ", text)
    text = _BLANK_LINES_RE.sub("\n", text)
    return text.strip()


def as_of_date(value: object, *, parser: Callable[[object], date | None] = parse_date) -> date:
    """Parse an as-of date/datetime value, falling back to the current UTC date."""
    parsed = parser(value)
    if parsed is not None:
        return parsed
    if isinstance(value, datetime):
        return value.astimezone(UTC).date()
    return datetime.now(UTC).date()


def cached_url_index(cache_dir: Path) -> dict[str, tuple[Path, dict]]:
    """Index a per-ticker HTTP cache by URL: ``url -> (body_path, metadata_payload)``."""
    index: dict[str, tuple[Path, dict]] = {}
    for meta in cache_dir.glob("*.json"):
        body = meta.with_suffix(".body")
        if not body.exists():
            continue
        try:
            payload = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        url = payload.get("url") if isinstance(payload, dict) else None
        if isinstance(url, str) and url:
            index[url] = (body, payload)
    return index


def annual_overlap_fraction(year_index: int, start_month: float, end_month: float) -> float:
    """Fraction of a 12-month forecast year overlapped by the active month interval."""
    year_start = year_index * 12.0
    year_end = year_start + 12.0
    overlap = max(0.0, min(end_month, year_end) - max(start_month, year_start))
    return min(1.0, overlap / 12.0)
