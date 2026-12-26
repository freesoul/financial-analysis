"""Multi-period historical operating KPI acquisition from cached primary documents.

Parses HTML financial/operating tables (with colspan-aware header alignment) and targeted narrative
evidence from cached SEC 8-K/6-K/10-K/10-Q/20-F/40-F documents. Every observation retains canonical
metric identity, raw issuer label, segment/section context, period start/end/kind, publication and
availability timestamps, value, scale/unit/currency, accounting basis, definition, source locator,
evidence id, extraction method, restatement/supersession status, confidence and limitations.

Cutoff resolution is explicit and shared: documents published after the analytical cutoff are never
used. Incompatible definitions and duplicate period values are retained as conflicts rather than
silently merged.
"""

from __future__ import annotations

import contextlib
import hashlib
import itertools
import json
import math
import re
from datetime import date, timedelta
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from .cutoffs import resolve_analytical_cutoff

SCHEMA = "operating_history_v1"

_MONTHS = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "sept": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}

# Ordered (specific first) metric rules. The canonical metric is generic; no ticker branching.
_METRIC_RULES: tuple[tuple[str, str, str], ...] = (
    (r"total\s+adobe\s+ending\s+arr|ending\s+arr|annualized\s+recurring\s+revenue|\barr\b", "arr", "currency"),
    (r"remaining\s+performance\s+obligations?|\brpo\b", "rpo", "currency"),
    (r"deferred\s+revenue", "deferred_revenue", "currency"),
    (r"subscription\s+revenue|subscription\s+and\s+services?\s+revenue", "subscription_revenue", "currency"),
    (r"product\s+revenue|^product$", "product_revenue", "currency"),
    (r"services?\s+and\s+other(?:\s+revenue)?|^services?\s+and\s+other$", "services_revenue", "currency"),
    (r"same[- ]store\s+rental\s+revenue|same[- ]store\s+rent(?:al)?\s+revenue", "same_store_revenue", "currency"),
    (r"rental\s+revenue|rent\s+revenue", "rental_revenue", "currency"),
    (r"installed\s+base\s+management(?:\s+sales)?", "service_revenue", "currency"),
    (r"\bnet\s+bookings\b|^bookings$|order\s+intake", "bookings", "currency"),
    (r"new\s+lithography\s+systems?\s+sold|systems?\s+sold|units?\s+sold", "units_sold", "count"),
    (r"paid\s+memberships?|global\s+streaming\s+paid\s+memberships?|ending\s+paid\s+memberships?|^memberships?$", "memberships", "count"),
    (r"paid\s+net\s+additions?", "memberships_additions", "count"),
    (r"average\s+revenue\s+per\s+(?:membership|user|subscriber)|revenue\s+per\s+(?:membership|user|subscriber)|\barpu\b", "arpu", "currency_per_unit"),
    (r"available\s+seat\s+miles|\basm\b", "available_seat_miles", "count"),
    (r"revenue\s+passenger\s+miles|\brpm\b", "revenue_passenger_miles", "count"),
    (r"passenger\s+load\s+factor|load\s+factor", "load_factor", "fraction"),
    (r"passenger\s+(?:mile\s+)?yield|\byield\b", "passenger_yield", "currency_per_unit"),
    (r"(?:total\s+)?revenue\s+per\s+available\s+seat\s+mile|\brasm\b", "rasm", "currency_per_unit"),
    (r"(?:total\s+)?cost\s+per\s+available\s+seat\s+mile|\bcasm\b", "casm", "currency_per_unit"),
    (r"(?:average\s+|all[- ]in\s+)?fuel\s+price|fuel\s+cost\s+per\s+gallon", "fuel_price", "currency_per_unit"),
    (r"fuel\s+consumption|gallons?\s+of\s+fuel", "fuel_consumption", "count"),
    (r"occupancy", "occupancy", "fraction"),
    (r"same[- ]store\s+rent\s+growth|same[- ]store\s+noi\s+growth", "same_store_growth", "fraction"),
    (
        r"funds\s+from\s+operations?(?:\s+available\s+to\s+common\s+stockholders?)?\s+per\s+(?:diluted\s+|common\s+|basic\s+and\s+diluted\s+)?shares?|\bffo\s+per\s+(?:diluted\s+|common\s+|basic\s+and\s+diluted\s+)?shares?",
        "ffo_per_share",
        "currency_per_share",
    ),
    (
        r"adjusted\s+funds\s+from\s+operations?(?:\s+available\s+to\s+common\s+stockholders?)?\s+per\s+(?:diluted\s+|common\s+|basic\s+and\s+diluted\s+)?shares?|\baffo\s+per\s+(?:diluted\s+|common\s+|basic\s+and\s+diluted\s+)?shares?",
        "affo_per_share",
        "currency_per_share",
    ),
    (r"adjusted\s+funds\s+from\s+operations?|\baffo\b", "affo", "currency"),
    (r"funds\s+from\s+operations?|\bffo\b", "ffo", "currency"),
    (r"net\s+income\s+available\s+to\s+common\s+stockholders?|net\s+income", "net_income", "currency"),
    (r"operating\s+income|income\s+from\s+operations|operating\s+profit", "operating_income", "currency"),
    (r"gross\s+profit", "gross_profit", "currency"),
    (r"cost\s+of\s+revenue|cost\s+of\s+sales", "cost_of_revenue", "currency"),
    (r"research\s+and\s+development(?:\s+expense)?", "rd_expense", "currency"),
    (r"sales\s+and\s+marketing(?:\s+expense)?", "sales_marketing_expense", "currency"),
    (r"general\s+and\s+administrative(?:\s+expense)?", "ga_expense", "currency"),
    (r"total\s+operating\s+expenses?", "operating_expense", "currency"),
    (r"income\s+before\s+income\s+taxes|pretax\s+income|pre[- ]tax\s+income", "pretax_income", "currency"),
    (r"(?:provision\s+for\s+|total\s+)?income\s+tax(?:es)?(?:\s+expense)?", "income_tax_expense", "currency"),
    (r"diluted\s+(?:net\s+income\s+per\s+share|earnings\s+per\s+share|eps)|\bdiluted\s+eps\b", "eps_diluted", "currency_per_share"),
    (r"shares?\s+used\s+to\s+compute\s+diluted|diluted\s+(?:weighted[- ]average\s+)?shares", "diluted_share_count", "count"),
    (r"net\s+cash\s+provided\s+by\s+operating\s+activities|cash\s+flows?\s+from\s+operating\s+activities|operating\s+cash\s+flow", "operating_cash_flow", "currency"),
    (r"purchases?\s+of\s+property\s+and\s+equipment|capital\s+expenditures?|\bcapex\b", "capex", "currency"),
    (r"share[- ]based\s+compensation|\bsbc\b", "sbc", "currency"),
    (r"cash\s+and\s+cash\s+equivalents", "cash_and_equivalents", "currency"),
    (r"short[- ]term\s+investments?", "short_term_investments", "currency"),
    (r"total\s+assets", "total_assets", "currency"),
    (r"total\s+(?:long[- ]term\s+)?debt|long[- ]term\s+debt", "total_debt", "currency"),
    (r"total\s+stockholders[\u2019']?\s+equity|total\s+shareholders[\u2019']?\s+equity|stockholders[\u2019']?\s+equity", "stockholders_equity", "currency"),
    (r"accounts?\s+receivable", "accounts_receivable", "currency"),
    (r"inventor(?:y|ies)", "inventory", "currency"),
    (
        (
            r"^(?:total\s+)?(?:net\s+)?(?:sales|revenues?)(?:\s+and\s+revenues?)?(?:,?\s*(?:adjusted|non[- ]gaap|gaap))?$"
            r"|^total\s+(?:net\s+)?sales(?:\s+and\s+revenues?)?$"
            r"|^(?:(?:total|consolidated|net)\s+)*operating\s+revenues?$"
            r"|^total\s+net\s+revenues?$"
            r"|^net\s+sales$|^total\s+revenues?$|^revenues?$"
            r"|^total\s+revenues?\s+from\s+\w.*$"
            r"|^revenues?\s+from\s+contracts?\s+with\s+customers?$"
            r"|^(?:consolidated\s+|total\s+|net\s+)*revenues?\s+and\s+financial\s+income$"
            r"|^total\s+(?:net\s+)?(?:operating\s+)?(?:sales|revenues?)$"
        ),
        "revenue",
        "currency",
    ),
    (r"operating\s+margin", "operating_margin", "fraction"),
    (r"gross\s+margin", "gross_margin", "fraction"),
    (r"y/y\s*%\s*growth|year[- ]over[- ]year\s+(?:revenue\s+)?growth", "revenue_growth", "fraction"),
)

_ACCOUNTING_BASIS_REPORTED = "reported"


class _TableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tables: list[list[list[dict]]] = []
        self._current: list[list[dict]] | None = None
        self._row: list[dict] | None = None
        self._cell: dict | None = None

    def handle_starttag(self, tag: str, attrs) -> None:
        attributes = dict(attrs)
        if tag == "table":
            self._current = []
        elif self._current is not None:
            if tag == "tr":
                self._row = []
            elif tag in {"td", "th"}:
                self._cell = {
                    "text": "",
                    "colspan": _int(attributes.get("colspan"), 1),
                    "rowspan": _int(attributes.get("rowspan"), 1),
                }

    def handle_endtag(self, tag: str) -> None:
        if self._current is None:
            return
        if tag in {"td", "th"} and self._cell is not None:
            if self._row is not None:
                self._row.append(self._cell)
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self._current.append(self._row)
            self._row = None
        elif tag == "table":
            self.tables.append(self._current)
            self._current = None

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell["text"] += data


def _int(value: Any, default: int) -> int:
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return default


def _plain_text(raw: str) -> str:
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw)
    text = re.sub(r"(?is)<(?:br|/p|/div|/tr|/li|/h[1-6])[^>]*>", "\n", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = text.replace("&nbsp;", " ").replace("\xa0", " ").replace("&amp;", "&").replace("&#8217;", "'").replace("&quot;", '"')
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text.strip()


def _grid(table: list[list[dict]]) -> list[list[str]]:
    rows: list[list[str]] = []
    for row in table:
        cells: list[str] = []
        for cell in row:
            text = " ".join(str(cell.get("text") or "").split())
            for offset in range(max(1, int(cell.get("colspan") or 1))):
                cells.append(text if offset == 0 else "")
        while cells and not cells[-1]:
            cells.pop()
        rows.append(cells)
    return rows


def _cache_index(cache_dir: Path) -> dict[str, tuple[Path, str, dict]]:
    index: dict[str, tuple[Path, str, dict]] = {}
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
            index[url] = (body, url, payload)
    return index


def _submissions_filing_dates(cache_dir: Path) -> dict[str, dict]:
    """Map SEC accession (digits) -> filing/acceptance metadata from cached submissions JSON."""
    mapping: dict[str, dict] = {}
    for path in cache_dir.glob("*.body"):
        try:
            raw = path.read_bytes().decode("utf-8", errors="ignore")
        except OSError:
            continue
        if '"filings"' not in raw[:5000] or '"recent"' not in raw[:5000]:
            continue
        try:
            payload = json.loads(raw)
        except ValueError:
            continue
        recent = ((payload.get("filings") or {}).get("recent") or {}) if isinstance(payload, dict) else {}
        columns = {key: values for key, values in recent.items() if isinstance(values, list)}
        count = len(columns.get("accessionNumber") or [])
        for index in range(count):
            accession = str(columns["accessionNumber"][index] or "").replace("-", "")
            if not accession:
                continue
            mapping[accession] = {
                "form": columns.get("form", [None] * count)[index],
                "filing_date": columns.get("filingDate", [None] * count)[index],
                "acceptance": columns.get("acceptanceDateTime", [None] * count)[index],
                "period": columns.get("reportDate", [None] * count)[index],
                "primary_document": columns.get("primaryDocument", [None] * count)[index],
            }
    return mapping


def _accession_from_url(url: str) -> str:
    match = re.search(r"/Archives/edgar/data/\d+/(\d{10,})/", url)
    return match.group(1) if match else ""


def _date_from_any(text: str) -> date | None:
    text = text.replace("\xa0", " ").strip()
    match = re.search(r"([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(\d{4})", text)
    if match:
        month = _MONTHS.get(match.group(1).lower())
        if month:
            try:
                return date(int(match.group(3)), month, int(match.group(2)))
            except ValueError:
                return None
    match = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", text)
    if match:
        try:
            return date(int(match.group(3)), int(match.group(1)), int(match.group(2)))
        except ValueError:
            return None
    return None


def _quarter_end(year: int, quarter: int) -> date:
    month = quarter * 3
    if month == 12:
        return date(year, 12, 31)
    return date(year, month + 1, 1) - timedelta(days=1)


def _period_from_token(token: str) -> tuple[date | None, str | None, int | None]:
    """Parse a standalone period token (full date, Q/FY token or bare year)."""
    clean = re.sub(r"\s+", " ", token.strip())
    full = _date_from_any(clean)
    if full:
        return full, None, None
    qmatch = re.search(r"\bQ([1-4])\s*['\u2019']?\s*(\d{2,4})\b", clean, re.IGNORECASE)
    if qmatch:
        year = int(qmatch.group(2))
        year = 2000 + year if year < 100 else year
        return _quarter_end(year, int(qmatch.group(1))), "quarter", int(qmatch.group(1))
    cmatch = re.search(r"\b([1-4])Q(\d{2})\b", clean, re.IGNORECASE)
    if cmatch:
        return _quarter_end(2000 + int(cmatch.group(2)), int(cmatch.group(1))), "quarter", int(cmatch.group(1))
    fymatch = re.search(r"\bFY\s*['\u2019']?\s*(\d{2,4})\b", clean, re.IGNORECASE)
    if fymatch:
        year = int(fymatch.group(1))
        year = 2000 + year if year < 100 else year
        return date(year, 12, 31), "annual", None
    ymatch = re.fullmatch(r"(?:19|20)\d{2}", clean)
    if ymatch:
        return date(int(clean), 12, 31), "annual_year_only", None
    mmatch = re.fullmatch(r"([A-Za-z]{3,9})\.?\s+((?:19|20)\d{2})", clean)
    if mmatch and mmatch.group(1).lower() in _MONTHS:
        year, month = int(mmatch.group(2)), _MONTHS[mmatch.group(1).lower()]
        return _quarter_end(year, (month - 1) // 3 + 1) if month in (3, 6, 9, 12) else date(year, month + 1, 1) - timedelta(days=1), "month", None
    return None, None, None


def _kind_from_group(text: str) -> str | None:
    low = text.lower()
    if re.search(r"(?:three\s+months?|quarters?)\s+ended", low) or low.strip() in {"quarter", "quarters"}:
        return "quarter"
    if re.search(r"(?:six|nine)\s+months?\s+ended", low) or "year to date" in low or "ytd" in low:
        return "ytd"
    if "year ended" in low or "twelve months" in low or "fiscal year" in low or "annual" in low:
        return "annual"
    if "month ended" in low or "months ended" in low:
        return "month"
    return None


_CHANGE_BLOCK_RE = re.compile(
    r"increase|decrease|change\s+from|variance|translation\s+benefit|excluding\s+currency|currency\s+translation\s+benefit|bridge|\d{4}\s+vs\.?\s+\d{4}",
    re.IGNORECASE,
)


def _month_day_fragment(cell: str) -> tuple[int, int] | None:
    """Month/day (without year) or full date in a header cell, as (month, day)."""
    text = re.sub(r"\s+", " ", str(cell or "").strip())
    match = re.fullmatch(r"([A-Za-z]{3,9})\.?\s+(\d{1,2}),?", text)
    if match and match.group(1).lower() in _MONTHS:
        return _MONTHS[match.group(1).lower()], int(match.group(2))
    full = _date_from_any(text)
    if full and len(text) <= 32:
        return full.month, full.day
    # Group headers ending in a month/day without a year ("For the Three Months Ended June 30").
    tail = re.search(r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s*$", text)
    if tail and tail.group(1).lower() in _MONTHS and not re.search(r"\b(?:19|20)\d{2}\b", text):
        return _MONTHS[tail.group(1).lower()], int(tail.group(2))
    return None


def _header_columns(rows: list[list[str]]) -> tuple[list[dict], int] | None:
    """Return ordered period columns [(date, kind, group_text, raw_token)] and data start row."""
    header_rows = rows[:7]
    best_row = None
    best_tokens: list[tuple[int, str]] = []
    for row_index, row in enumerate(header_rows):
        tokens = []
        for col_index, cell in enumerate(row):
            if not cell or not cell.strip():
                continue
            candidate = cell.strip()
            if len(candidate) > 60:
                continue
            if _period_from_token(candidate)[0] is not None:
                tokens.append((col_index, candidate))
        if len(tokens) > len(best_tokens):
            best_row = row_index
            best_tokens = tokens
    if best_row is None or not best_tokens:
        return None
    # Group labels above the period-token row (colspan-expanded grid positions).
    group_positions: list[tuple[int, str]] = []
    for row_index in range(best_row):
        for col_index, cell in enumerate(header_rows[row_index]):
            if not cell or not cell.strip():
                continue
            if _kind_from_group(cell):
                group_positions.append((col_index, cell.strip()))
    # Sometimes group label is on the same row as years/full dates in a separate cell.
    for col_index, cell in enumerate(header_rows[best_row]):
        if cell and _kind_from_group(cell):
            group_positions.append((col_index, cell.strip()))
    group_positions.sort()
    # Block labels above the period row (e.g. "Reported amount" / "Increase/(decrease)",
    # "Amount" / "Increase/(decrease) excluding currency translation"). The nearest label
    # at or before the column (preferring rows closest to the period row) names its block;
    # change/bridge blocks are not period levels and their columns are dropped below.
    block_candidates: list[tuple[int, int, str]] = []  # (position, row_index, text)
    for row_index in range(best_row):
        for col_index, cell in enumerate(header_rows[row_index]):
            if cell and cell.strip() and len(cell.strip()) <= 80 and _period_from_token(cell.strip())[0] is None:
                block_candidates.append((col_index, row_index, cell.strip()))
    # Month/day fragments stacked above bare-year tokens (e.g. "September 30," over
    # "2026", "For the Three Months Ended June 30" over the 2026/2025 column pair).
    # A fragment at or before the column position applies to that column.
    fragment_positions: list[tuple[int, int, tuple[int, int]]] = []  # (position, row, fragment)
    for row_index in range(best_row):
        for col_index, cell in enumerate(header_rows[row_index]):
            if not cell:
                continue
            fragment = _month_day_fragment(cell)
            if fragment:
                fragment_positions.append((col_index, row_index, fragment))

    def _fragment_for(position: int) -> tuple[int, int] | None:
        eligible = [item for item in fragment_positions if item[0] <= position]
        if not eligible:
            return fragment_positions[0][2] if fragment_positions else None
        return max(eligible, key=lambda item: (item[0], item[1]))[2]

    columns: list[dict] = []
    seen_periods: set[tuple[date, str]] = set()
    for position, token in best_tokens:
        parsed, kind_token, quarter = _period_from_token(token)
        group_text = None
        for group_pos, text in group_positions:
            if group_pos <= position:
                group_text = text
            else:
                break
        block_text = None
        eligible_blocks = [item for item in block_candidates if item[0] <= position]
        if eligible_blocks:
            block_text = max(eligible_blocks, key=lambda item: (item[0], item[1]))[2]
        elif block_candidates:
            # First block label may be centred over its columns and start after the first one.
            block_text = min(block_candidates, key=lambda item: (item[0], -item[1]))[2]
        if block_text and _CHANGE_BLOCK_RE.search(block_text):
            continue
        kind = kind_token or _kind_from_group(group_text or "")
        if parsed and kind == "annual_year_only":
            kind = _kind_from_group(group_text or "") or "annual"
        if parsed and kind and kind != "annual_year_only":
            # A month/day from a group header supplies a missing month/day for bare years / quarters.
            group_date = _date_from_any(group_text or "")
            fragment = _fragment_for(position)
            if fragment is None and group_date is not None:
                fragment = (group_date.month, group_date.day)
            if fragment and (re.fullmatch(r"(?:19|20)\d{2}", token.strip()) or re.search(r"\bFY", token, re.IGNORECASE)):
                with contextlib.suppress(ValueError):
                    parsed = date(parsed.year, fragment[0], fragment[1])
        if parsed is None or kind is None:
            continue
        # Identical (date, kind) columns repeated under change/translation/% blocks are
        # not additional period levels; the leftmost (reported-amount) column wins.
        period_key = (parsed, kind)
        if period_key in seen_periods:
            continue
        seen_periods.add(period_key)
        columns.append(
            {
                "position": position,
                "date": parsed,
                "kind": kind,
                "group": group_text,
                "block": block_text,
                "raw_token": token,
                "quarter": quarter,
            }
        )
    if not columns:
        return None
    return columns, best_row + 1


def _section_from_label(label: str) -> str | None:
    low = label.lower().strip()
    if low.endswith(":"):
        return low.rstrip(":").strip()
    return None


def _metric_for_label(label: str, section: str | None) -> tuple[str | None, str | None, str | None]:
    clean = " ".join(label.replace("\xa0", " ").split())
    clean = re.sub(r"\s*\(\d+\)\s*$", "", clean)
    # Trailing parenthetical references/bases do not change the line identity
    # ("NET REVENUE (Notes 20, 31 and 37)", "Operating income (loss)", "Total revenues (in millions)").
    clean = re.sub(r"\s*\([^)]{1,48}\)\s*$", "", clean).strip()
    clean = clean.strip(" :")
    low = clean.lower()
    if not low or len(low) > 120:
        return None, None, None
    # An occupancy *expense/cost* line is a currency amount, not an occupancy rate.
    if "occupancy" in low and ("expense" in low or "cost" in low):
        return None, None, clean
    # Share-count rows mentioning FFO/AFFO are share counts, not funds-from-operations totals.
    if re.search(r"shares?\s+outstanding", low) or ("weighted" in low and "shares" in low):
        metric = "diluted_share_count" if "diluted" in low else "share_count"
        return metric, "count", clean
    # Generic labels under a section heading.
    if low == "subscription":
        if section and "revenue" in section:
            return "subscription_revenue", "currency", clean
        return None, None, clean
    if low == "product":
        if section and "revenue" in section:
            return "product_revenue", "currency", clean
        return None, None, clean
    if low in {"services and other", "services and other revenue"}:
        return "services_revenue", "currency", clean
    for pattern, metric, unit_kind in _METRIC_RULES:
        if re.search(pattern, low, re.IGNORECASE):
            return metric, unit_kind, clean
    return None, None, clean


def _parse_number(token: str) -> float | None:
    text = " ".join(token.replace("\xa0", " ").split())
    if not text:
        return None
    if text in {"\u2014", "\u2013", "-", "n/a", "N/A", "NM", "nm"}:
        return None
    negative = text.startswith("(") and text.endswith(")")
    cleaned = text.replace("$", "").replace("€", "").replace("£", "").replace("¥", "").replace("%", "").replace(",", "")
    cleaned = cleaned.replace("(", "").replace(")", "").strip()
    if not re.fullmatch(r"-?\d+(?:\.\d+)?", cleaned):
        return None
    value = float(cleaned)
    if negative:
        value = -abs(value)
    if "%" in token:
        value = value / 100.0
    return value


def _row_tokens(row: list[str]) -> tuple[str, list[tuple[str, float | None, int, bool]]]:
    label_index = None
    label_parts: list[str] = []
    for index, cell in enumerate(row):
        if not cell or not cell.strip():
            continue
        if re.search(r"[A-Za-z]{2,}", cell) and _parse_number(cell) is None:
            if label_index is None:
                label_index = index
            if index - label_index <= 2 and len(label_parts) < 2 and not re.search(r"\d{4}", cell):
                label_parts.append(cell.strip())
                continue
            break
    if label_index is None:
        return "", []
    label = " ".join(label_parts).strip()
    tokens: list[tuple[str, float | None, int, bool]] = []
    for index in range(label_index + len(label_parts), len(row)):
        cell = row[index]
        if not cell or not cell.strip():
            continue
        text = cell.strip()
        if text in {"$", "€", "£", "¥", "%"} or text in {")", "("}:
            continue
        number = _parse_number(text)
        if number is None and re.fullmatch(r"[\u2014\u2013-]", text):
            tokens.append((text, None, index, False))
            continue
        if number is not None:
            # A standalone "%" cell immediately after the number marks a percentage value.
            is_percent = "%" in text
            if not is_percent:
                for following in row[index + 1 : index + 3]:
                    if following and following.strip():
                        is_percent = following.strip() == "%"
                        break
            tokens.append((text, number, index, is_percent))
    return label, tokens


def _align_tokens(columns: list[dict], tokens: list[tuple]) -> list[tuple[dict, tuple[str, float | None, bool]]] | None:
    if not tokens:
        return None
    positions = sorted((int(column["position"]), idx) for idx, column in enumerate(columns))
    mapped: dict[int, tuple[dict, tuple[str, float | None, bool]]] = {}
    for token in tokens:
        position = int(token[2])
        eligible = [(header_pos, idx) for header_pos, idx in positions if header_pos <= position]
        if not eligible:
            continue
        _, column_index = max(eligible, key=lambda pair: pair[0])
        if column_index in mapped:
            # Interleaved %/change columns also fall under this period header. The
            # leftmost token for a column is the reported amount; later tokens are
            # change/percent companions and must not abort or overwrite the row.
            continue
        is_percent = bool(token[3]) if len(token) > 3 else False
        mapped[column_index] = (columns[column_index], (token[0], token[1], is_percent))
    return [mapped[idx] for idx in sorted(mapped)] or None


def _table_scale(rows: list[list[str]], hint: str = "") -> tuple[float, str]:
    text = (hint + " " + " ".join(" ".join(row) for row in rows)).lower()
    if "in billions" in text or "in billion" in text:
        return 1e9, "billions"
    if "in millions" in text or "in million" in text:
        return 1e6, "millions"
    if "in thousands" in text or "in thousand" in text:
        return 1e3, "thousands"
    return 1e6, "assumed_millions"


def _normalise_value(raw: float, unit_kind: str, scale: float, currency: str | None, scale_label: str = "assumed_millions") -> tuple[float, str]:
    if unit_kind == "fraction":
        if abs(raw) > 1.5 and abs(raw) <= 100.0:
            raw = raw / 100.0
        return raw, "fraction"
    if unit_kind == "currency":
        return raw * scale / 1e6, "m"
    if unit_kind == "currency_per_share":
        return raw, "usd_per_share" if (currency or "USD") == "USD" else "per_share"
    if unit_kind == "currency_per_unit":
        return raw, "currency_per_unit"
    if unit_kind == "count":
        # Counts in tables may be expressed in millions/thousands or absolute. The default
        # "assumed_millions" applies only to currency captions; counts remain absolute units unless
        # the table explicitly states a scale.
        if scale_label == "millions":
            return raw, "millions"
        if scale_label == "thousands":
            return raw, "thousands"
        if scale_label == "billions":
            return raw, "billions"
        return raw, "units"
    return raw, unit_kind


def _period_bounds(period_end: date, kind: str) -> tuple[date, date]:
    if kind == "annual":
        return period_end - timedelta(days=364), period_end
    if kind == "ytd":
        return date(period_end.year, 1, 1), period_end
    if kind == "quarter":
        return period_end - timedelta(days=91), period_end
    if kind == "month":
        return period_end.replace(day=5), period_end
    return period_end - timedelta(days=91), period_end


def extract_observations_from_html(
    html: str,
    *,
    source_url: str,
    published_at: str,
    available_at: str,
    evidence_id: str,
    company_id: str,
    currency: str | None,
    document_period_hint: date | None = None,
) -> dict:
    hints: list[str] = []
    table_ends = [match.end() for match in re.finditer(r"</table\s*>", html, re.IGNORECASE)]
    for match in re.finditer(r"<table\b", html, re.IGNORECASE):
        # Caption search window: preceding non-table text since the previous table,
        # bounded to a generous window because SEC spacer markup can separate a
        # "(in thousands)" caption from its table by many thousands of characters.
        window_start = max(0, match.start() - 20000)
        previous_ends = [end for end in table_ends if end <= match.start()]
        if previous_ends:
            window_start = max(window_start, previous_ends[-1])
        prefix = _plain_text(html[window_start : match.start()]).lower()
        nearest = ""
        for keyword in ("in thousands", "in millions", "in billions", "in million", "in billion"):
            pos = prefix.rfind(keyword)
            if pos > prefix.rfind(nearest or "\x00"):
                nearest = keyword
        hints.append(nearest)
    parser = _TableParser()
    try:
        parser.feed(html)
    except Exception:  # pylint: disable=broad-except
        parser.tables = []
    observations: list[dict] = []
    limitations: list[str] = []
    for table_index, table in enumerate(parser.tables):
        rows = _grid(table)
        if len(rows) < 2:
            continue
        header = _header_columns(rows)
        if header is None:
            continue
        columns, data_start = header
        scale, scale_label = _table_scale(rows, hints[table_index] if table_index < len(hints) else "")
        section: str | None = None
        # Percent-composition tables ("(Percent of Net Sales)", "% of total ...") contain
        # percentages in every column; currency/count levels must not be read from them.
        table_percent = bool(re.search(r"percent\s+of|% of|percentage\s+of", " ".join(" ".join(row) for row in rows[:data_start]).lower()))
        for row_index in range(data_start, len(rows)):
            row = rows[row_index]
            if not any(cell.strip() for cell in row):
                continue
            label, tokens = _row_tokens(row)
            if not label:
                continue
            new_section = _section_from_label(label)
            if new_section is not None and not tokens:
                section = new_section
                continue
            # Track section-like rows even when label ends with ':' and has no tokens.
            if label.endswith(":") and not tokens:
                section = label.rstrip(":").lower()
                continue
            if not tokens and re.search(r"[A-Za-z]{2,}", label):
                # A row without values introduces a section/segment heading, unless it is
                # a scale/unit caption ("(In millions, except per share data)"), which is
                # table metadata and must never become a segment or section.
                if re.match(r"\(?\s*(?:in|stated\s+in|amounts\s+in)\s+(?:thousands|millions|billions)\b", label.lower().strip()):
                    continue
                section = label.strip().rstrip(":")
                if "revenue" in section.lower() and len(section) <= 40:
                    continue
            metric, unit_kind, raw_label = _metric_for_label(label, section)
            if metric is None or unit_kind is None:
                continue
            if metric == "revenue" and re.search(r"proceeds|%\s*of|percentage\s+of|growth|increase|decrease|yield|margin", label.lower()):
                continue
            # A "%" in the row label marks a percentage row; currency levels must not be read from it.
            if unit_kind != "fraction" and "%" in label:
                continue
            if table_percent and unit_kind != "fraction":
                continue
            generic_sections = re.compile(
                r"statement|operation|balance|asset|liabilit|expense|cash\s+flow|financial\s+position|revenue|cost\s+of"
                r"|in\s+(?:thousands|millions|billions)|except\s+per\s+share|translation\s+benefit|by\s+category|classes\s+of|similar\s+products|\d+\s+weeks?\s+ended|^amount$",
                re.IGNORECASE,
            )
            segment = section if section and not generic_sections.search(section) and len(section) <= 60 else None
            aligned = _align_tokens(columns, tokens)
            if not aligned:
                continue
            for column, (_token, raw_value, is_percent_token) in aligned:
                column_context = f"{column.get('raw_token') or ''} {column.get('group') or ''}".lower()
                if re.search(r"\b(?:forecast|guidance|target|outlook|expected|projected)\b", column_context):
                    continue
                try:
                    published_date = date.fromisoformat(str(published_at)[:10])
                except ValueError:
                    published_date = None
                if published_date is not None and column["date"] > published_date:
                    # A period ending after publication cannot be a reported actual; it is a
                    # forecast column (e.g. "Q1'25 Forecast"), not historical operating evidence.
                    continue
                if raw_value is None or not math.isfinite(raw_value):
                    continue
                if is_percent_token and unit_kind != "fraction":
                    # A percentage companion value under a currency/count heading is not a level.
                    continue
                if metric == "units_sold":
                    normalised, unit = raw_value, "units"
                else:
                    normalised, unit = _normalise_value(raw_value, unit_kind, scale, currency, scale_label)
                if unit_kind == "fraction" and metric != "revenue_growth" and abs(normalised) > 1.5:
                    # Rates/margins/occupancy outside [-1.5, 1.5] are misread currency amounts
                    # (e.g. an "Occupancy" expense line), never plausible fractions.
                    continue
                kind = column["kind"]
                period_start, period_end = _period_bounds(column["date"], kind)
                limitations_for_obs: list[str] = []
                confidence = "high"
                if scale_label == "assumed_millions":
                    confidence = "medium"
                    limitations_for_obs.append("table scale caption absent; currency values assumed millions")
                if kind == "ytd":
                    limitations_for_obs.append("year-to-date cumulative period; not standalone quarter")
                if metric in {"subscription_revenue", "product_revenue", "services_revenue"} and section and "cost" in section:
                    continue
                observations.append(
                    {
                        "schema": SCHEMA,
                        "canonical_metric": metric,
                        "issuer": company_id,
                        "segment": segment,
                        "geography": None,
                        "period_start": period_start.isoformat(),
                        "period_start_basis": "derived_from_period_kind",
                        "period_end": period_end.isoformat(),
                        "period_kind": kind,
                        "available_at": available_at,
                        "published_at": published_at,
                        "value": normalised,
                        "currency": currency if unit_kind.startswith("currency") else None,
                        "unit": unit,
                        "scale": "millions" if unit == "m" else scale_label,
                        "accounting_basis": "adjusted" if re.search(r"non[- ]gaap|adjusted", raw_label.lower()) else "reported",
                        "measurement_basis": "average" if re.search(r"average", raw_label.lower()) else "reported_point_or_period",
                        "definition": raw_label,
                        "source_url": source_url,
                        "locator": f"table[{table_index}] row[{row_index}] col[{column['position']}] raw_token={column['raw_token']}",
                        "evidence_id": evidence_id,
                        "extraction_method": "html_table",
                        "restatement_status": "original",
                        "supersession_status": "current",
                        "confidence": confidence,
                        "limitations": limitations_for_obs,
                    }
                )
    if not observations:
        limitations.append("no compatible period-labelled operating/financial table rows were extracted")
    return {
        "observations": observations,
        "table_count": len(parser.tables),
        "limitations": limitations,
    }


def _document_period_hint(text: str) -> date | None:
    patterns = (
        r"(?:three|six|nine)\s+months\s+ended\s+([A-Za-z]{3,9}\.?\s+\d{1,2},\s+\d{4})",
        r"quarter\s+ended\s+([A-Za-z]{3,9}\.?\s+\d{1,2},\s+\d{4})",
        r"year\s+ended\s+([A-Za-z]{3,9}\.?\s+\d{1,2},\s+\d{4})",
    )
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            value = _date_from_any(match.group(1))
            if value:
                return value
    return None


def _release_date_from_text(text: str) -> date | None:
    match = re.search(r"FOR\s+IMMEDIATE\s+RELEASE.{0,160}?([A-Z][a-z]{2,8}\.?\s+\d{1,2},\s+\d{4})", text, re.IGNORECASE | re.DOTALL)
    if match:
        return _date_from_any(match.group(1))
    match = re.search(r"\b(?:dated|released|announced)\s+([A-Z][a-z]{2,8}\.?\s+\d{1,2},\s+\d{4})", text, re.IGNORECASE)
    return _date_from_any(match.group(1)) if match else None


def _select_documents(
    document: dict,
    cache_dir: Path,
    cutoff_date: date,
    *,
    ticker: str | None,
    cik: str | None = None,
) -> tuple[list[dict], list[str]]:
    index = _cache_index(cache_dir)
    filing_dates = _submissions_filing_dates(cache_dir)
    # Include filings referenced by the document plus any cached SEC HTML filings (releases/financials)
    # with a resolvable publication timestamp.
    selected: list[dict] = []
    limitations: list[str] = []
    seen: set[str] = set()
    cik_digits = re.sub(r"\D", "", str(cik or "")) if cik else ""
    for url, (body_path, url_value, _metadata) in sorted(index.items()):
        if "/Archives/edgar/data/" not in url:
            continue
        if cik_digits and f"/Archives/edgar/data/{cik_digits}/" not in url and f"/Archives/edgar/data/{int(cik_digits)}/" not in url:
            continue
        lower = url.lower()
        if lower.endswith(("index.json", ".xml", ".txt", ".pdf")):
            continue
        if not lower.endswith((".htm", ".html")):
            continue
        accession = _accession_from_url(url)
        filing = filing_dates.get(accession)
        published = None
        if filing:
            published = str(filing.get("acceptance") or filing.get("filing_date") or "")[:10]
        try:
            raw = body_path.read_bytes().decode("utf-8", errors="ignore")
        except OSError:
            continue
        text = _plain_text(raw)
        if not published:
            # Parse an explicit issuer release date; no fallback to retrieval time (would leak).
            release_date = _release_date_from_text(text)
            if release_date:
                published = release_date.isoformat()
            else:
                continue
        try:
            published_date = date.fromisoformat(published[:10])
        except ValueError:
            continue
        if published_date > cutoff_date:
            continue
        filename = url.rsplit("/", 1)[-1].lower()
        is_release = bool(re.search(r"(?:ex99|exhibit99|991|pressrelease|earnings|financialresult|revenue|suppl|shareholder|letter|announc)", filename))
        form = str((filing or {}).get("form") or "")
        # 6-K reports from foreign private issuers routinely furnish interim/annual
        # financial statements (e.g. consolidated quarterly reports) that are the only
        # periodic-table source for non-US issuers.
        is_periodic = form.upper() in {"10-K", "10-Q", "20-F", "40-F", "6-K"}
        if not is_release and not is_periodic:
            continue
        if url_value in seen:
            continue
        seen.add(url_value)
        selected.append(
            {
                "url": url_value,
                "body_path": body_path,
                "raw": raw,
                "text": text,
                "published_at": published_date.isoformat() + "T00:00:00+00:00",
                "period_hint": _document_period_hint(text),
                "form": form or None,
                "filename": filename,
            }
        )
    if not selected:
        limitations.append("no cached primary filings/releases with an explicit point-in-time publication date were found")
    return selected, limitations


def _group_key_text(value: Any) -> str:
    """Case/punctuation-insensitive identity for definitions and segment labels.

    Identical labels differing only in capitalisation/punctuation ("Net Operating
    Revenues" vs "Net operating revenues") are the same definition and must not be
    split into fragmented single-definition series.
    """
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).split())


def _aggregate_series(observations: list[dict]) -> dict:
    grouped: dict[tuple, dict] = {}
    conflicts: list[dict] = []
    for obs in observations:
        key = (
            obs.get("canonical_metric"),
            _group_key_text(obs.get("segment")) or None,
            obs.get("geography"),
            obs.get("period_kind"),
            obs.get("unit"),
            obs.get("currency"),
            obs.get("accounting_basis"),
            _group_key_text(obs.get("definition")),
        )
        bucket = grouped.setdefault(
            key,
            {
                "canonical_metric": key[0],
                "segment": obs.get("segment"),
                "geography": key[2],
                "period_kind": key[3],
                "unit": key[4],
                "currency": key[5],
                "accounting_basis": key[6],
                "definition": obs.get("definition"),
                "observations": [],
            },
        )
        bucket["observations"].append(obs)
    series: list[dict] = []
    for key in sorted(grouped, key=lambda item: tuple(str(part or "") for part in item)):
        bucket = grouped[key]
        by_period: dict[str, dict] = {}
        for obs in sorted(bucket["observations"], key=lambda row: (str(row.get("published_at") or ""), str(row.get("evidence_id")))):
            period_key = str(obs.get("period_end"))
            existing = by_period.get(period_key)
            if existing is None:
                by_period[period_key] = obs
                continue
            same_value = existing.get("value") is not None and obs.get("value") is not None and math.isclose(float(existing["value"]), float(obs["value"]), rel_tol=1e-6, abs_tol=1e-9)
            same_publication = str(obs.get("published_at") or "") <= str(existing.get("published_at") or "")
            retained = existing if same_publication else obs
            if not same_value:
                conflicts.append(
                    {
                        "canonical_metric": key[0],
                        "period_end": period_key,
                        "existing_value": existing.get("value"),
                        "existing_source": existing.get("source_url"),
                        "restated_value": obs.get("value"),
                        "restated_source": obs.get("source_url"),
                        "retained_value": retained.get("value"),
                        "retained_source": retained.get("source_url"),
                        "resolution": (
                            "same publication; earlier primary-statement observation retained; conflicting observation superseded"
                            if same_publication
                            else "latest available publication used; earlier observation marked superseded"
                        ),
                    }
                )
            if same_publication:
                # Same filing: the primary statement table precedes notes/segment tables in
                # document order, so keep the first observation and retain the conflict.
                # A strictly later publication supersedes (restatement/comparative update).
                if not same_value:
                    obs["supersession_status"] = "superseded_by_later_filing"
                continue
            if not same_value:
                existing["supersession_status"] = "superseded_by_later_filing"
            # If the later document reports the same value (comparative), prefer later publication metadata.
            by_period[period_key] = obs
        ordered = [by_period[period] for period in sorted(by_period)]
        if ordered:
            latest = ordered[-1]
            latest["supersession_status"] = "current"
        if len(ordered) >= 2 and key[3] == "quarter":
            try:
                dates = [date.fromisoformat(str(row.get("period_end"))[:10]) for row in ordered]
                gaps = [abs((b - a).days) for a, b in itertools.pairwise(dates)]
                if gaps and sum(gap > 300 for gap in gaps) > len(gaps) / 2:
                    for row in ordered:
                        row["period_kind"] = "annual"
                        end_date = date.fromisoformat(str(row.get("period_end"))[:10])
                        row["period_start"] = (end_date - timedelta(days=364)).isoformat()
                        row["limitations"] = [*list(row.get("limitations") or []), "period kind corrected from quarter to annual from consecutive annual period spacing"]
            except ValueError:
                pass
        # Definition continuity: a series is only comparable when its canonical identity + definition
        # group matches; conflicting definitions are separate series (never spliced).
        series.append(
            {
                "canonical_metric": bucket["canonical_metric"],
                "segment": bucket["segment"],
                "geography": bucket["geography"],
                "period_kind": bucket["period_kind"],
                "unit": bucket["unit"],
                "currency": bucket["currency"],
                "accounting_basis": bucket["accounting_basis"],
                "definition": bucket["definition"],
                "observation_count": len(ordered),
                "periods": [str(row.get("period_end")) for row in ordered],
                "values": [row.get("value") for row in ordered],
                "observations": ordered,
                "comparable": len(ordered) >= 2,
                "comparability_note": "same canonical metric, segment, unit, currency, accounting basis and definition" if len(ordered) >= 2 else "single observation; no trend extrapolation",
            }
        )
    return {"series": series, "conflicts": conflicts}


def acquire_operating_history(
    document: dict,
    *,
    cache_dir: str | Path,
    as_of: str | None = None,
    ticker: str | None = None,
    max_documents: int = 400,
) -> dict:
    resolution = resolve_analytical_cutoff(document if as_of is None else None, as_of=as_of)
    if not resolution.ok:
        return {
            "available": False,
            "schema": SCHEMA,
            "cutoff_resolution": resolution.as_dict(),
            "refusal": resolution.refusal,
            "observations": [],
            "series": [],
            "conflicts": [],
            "documents": [],
            "limitations": [f"historical operating data refused: {resolution.status}"],
        }
    cutoff_date = resolution.cutoff_date
    cache_path = Path(cache_dir)
    if not cache_path.exists():
        return {
            "available": False,
            "schema": SCHEMA,
            "cutoff_resolution": resolution.as_dict(),
            "observations": [],
            "series": [],
            "conflicts": [],
            "documents": [],
            "limitations": ["per-ticker document cache does not exist"],
        }
    identity = document.get("identity") or {}
    company_id = str((document.get("financial_package") or {}).get("company_inputs", {}).get("company_id") or ticker or identity.get("ticker") or "").lower()
    currency = (document.get("financial_package") or {}).get("reporting_currency") or identity.get("reporting_currency") or (document.get("market") or {}).get("currency")
    selected, select_limits = _select_documents(
        document,
        cache_path,
        cutoff_date,
        ticker=ticker,
        cik=identity.get("cik"),
    )
    documents_summary = []
    observations: list[dict] = []
    limitations = list(select_limits)
    for doc in selected[:max_documents]:
        doc_hash = hashlib.sha256(doc["url"].encode()).hexdigest()[:12]
        result = extract_observations_from_html(
            doc["raw"],
            source_url=doc["url"],
            published_at=doc["published_at"],
            available_at=doc["published_at"],
            evidence_id=f"OH_{doc_hash}",
            company_id=company_id,
            currency=currency,
            document_period_hint=doc.get("period_hint"),
        )
        observations.extend(result["observations"])
        documents_summary.append(
            {
                "source_url": doc["url"],
                "form": doc.get("form"),
                "published_at": doc["published_at"],
                "period_hint": doc["period_hint"].isoformat() if doc.get("period_hint") else None,
                "tables": result["table_count"],
                "observations": len(result["observations"]),
                "limitations": result["limitations"],
            }
        )
    aggregated = _aggregate_series(observations)
    if observations:
        limitations.append("table-derived observations default to the table caption scale; per-share/percentage/unit rows are preserved separately")
    return {
        "available": bool(observations),
        "schema": SCHEMA,
        "issuer": company_id,
        "reporting_currency": currency,
        "cutoff_resolution": resolution.as_dict(),
        "cutoff": resolution.cutoff.isoformat(),
        "documents": documents_summary,
        "document_count": len(documents_summary),
        "observation_count": len(observations),
        "observations": observations,
        "series": aggregated["series"],
        "conflicts": aggregated["conflicts"],
        "limitations": limitations,
    }


def comparable_series_summary(history: dict) -> dict:
    """Summarize comparable-period counts by canonical metric/definition (for coverage reporting)."""
    out: dict[str, dict] = {}
    for series in history.get("series") or []:
        metric = series.get("canonical_metric")
        bucket = out.setdefault(
            metric,
            {
                "series_count": 0,
                "comparable_series_count": 0,
                "max_comparable_periods": 0,
                "period_kinds": set(),
                "units": set(),
            },
        )
        bucket["series_count"] += 1
        if series.get("comparable"):
            bucket["comparable_series_count"] += 1
        bucket["max_comparable_periods"] = max(bucket["max_comparable_periods"], int(series.get("observation_count") or 0))
        if series.get("period_kind"):
            bucket["period_kinds"].add(series["period_kind"])
        if series.get("unit"):
            bucket["units"].add(series["unit"])
    return {
        metric: {
            **bucket,
            "period_kinds": sorted(bucket["period_kinds"]),
            "units": sorted(bucket["units"]),
        }
        for metric, bucket in sorted(out.items())
    }
