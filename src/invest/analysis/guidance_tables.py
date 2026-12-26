"""Deterministic extraction of guidance-table rows from complete HTML documents.

Handles two common layouts without rewriting issuer labels:
- column-per-period guidance tables (e.g., "Revised 2026 Guidance" vs "Prior 2026 Guidance" vs
  "YTD Actuals"): only the current guidance column is emitted; prior guidance and actual columns are
  ignored, so they stay meaningful negatives.
- period-header tables (e.g., 4Q26 / FY 2026), including side-by-side (label, value) cell pairs.

Every snippet preserves the issuer row label and source value, adds an explicit period/guidance
context understood by the production parser, and carries no fabricated numbers.
"""

from __future__ import annotations

import re

from .operating_history import _grid, _period_from_token, _TableParser


def _period_label(token: str) -> tuple[str | None, str | None]:
    """Return (normalized parser period, human snippet period text)."""
    parsed = _period_from_token(token) if token else (None, None, None)
    date_value, kind, quarter = parsed
    text = str(token or "").strip()
    if date_value is not None and kind == "quarter" and quarter is not None:
        period = f"Q{quarter}{date_value.year}"
        return period, f"Q{quarter} {date_value.year}"
    fy = re.search(r"\b(?:FY\s*)?(20\d{2})\b", text, re.IGNORECASE)
    if fy and (kind == "annual" or re.search(r"\b(?:FY|full[- ]year|year)\b", text, re.IGNORECASE)):
        return f"FY{fy.group(1)}", f"FY{fy.group(1)}"
    if date_value is not None and kind == "annual":
        return f"FY{date_value.year}", f"FY{date_value.year}"
    if fy:
        return f"FY{fy.group(1)}", f"FY{fy.group(1)}"
    return None, None


def _clean_cell(text: str) -> str:
    return " ".join(str(text or "").replace("\xa0", " ").split())


def _looks_like_value(text: str) -> bool:
    return bool(re.search(r"\d", text) and re.search(r"[$€£¥%]|billion|million|bps|basis|to|-|\u2013|above|approx|approximately|\d", text, re.IGNORECASE))


def _snippet(period_text: str, label: str, value: str) -> str:
    label_clean = _clean_cell(label)
    value_clean = _clean_cell(value)
    # Preserve original label; add deterministic scale context from explicit header notation only.
    if re.search(r"\(\s*\$?\s*B\s*\)", label_clean, re.IGNORECASE) and not re.search(r"billion|million", value_clean, re.IGNORECASE):
        number_match = re.search(r"[$€£]?\s*\d+(?:\.\d+)?", value_clean)
        if number_match:
            value_clean = re.sub(r"([$€£]?\s*\d+(?:\.\d+)?)", r"\1 billion", value_clean, count=1)
    if re.search(r"free\s+cash\s+flow", label_clean, re.IGNORECASE) and re.search(r"billion", value_clean, re.IGNORECASE) is None and "." in value_clean:
        pass
    return f"{period_text} guidance: {label_clean} {value_clean}"


def extract_guidance_table_snippets(html: str) -> list[str]:
    if "<table" not in str(html).lower():
        return []
    # Context immediately before each table (guidance/outlook caption).
    table_hints: list[str] = []
    for match in re.finditer(r"<table\b", html, re.IGNORECASE):
        prefix = html[max(0, match.start() - 1800) : match.start()]
        plain = re.sub(r"(?s)<[^>]+>", " ", prefix)
        plain = _clean_cell(plain).lower()
        table_hints.append(plain[-300:])
    parser = _TableParser()
    try:
        parser.feed(html)
    except Exception:  # pylint: disable=broad-except
        return []
    snippets: list[str] = []
    for table_index, table in enumerate(parser.tables):
        rows = _grid(table)
        if len(rows) < 2:
            continue
        hint = table_hints[table_index] if table_index < len(table_hints) else ""
        # Locate header row with guidance columns or period tokens.
        header_index = None
        period_columns: list[tuple[int, str, str]] = []  # (position, parser period, display)
        for row_index, row in enumerate(rows[:7]):
            cells = [(_clean_cell(cell), index) for index, cell in enumerate(row) if _clean_cell(cell)]
            if not cells:
                continue
            guidance_cells = [
                (text, position)
                for text, position in cells
                if re.search(r"\b(?:guidance|outlook|targets?|forecast)\b", text, re.IGNORECASE) and not re.search(r"\b(?:prior|previous|actual|historical|reported)\b", text, re.IGNORECASE)
            ]
            if guidance_cells:
                selected = []
                for text, position in guidance_cells:
                    period, display = _period_label(text)
                    if period is None:
                        # Year may appear adjacent in the same header row ("Revised 2026 Guidance").
                        year = re.search(r"(20\d{2})", text)
                        if year:
                            period, display = f"FY{year.group(1)}", f"FY{year.group(1)}"
                    if period:
                        selected.append((position, period, display))
                if selected:
                    header_index = row_index
                    period_columns = selected
                    break
            token_cells = []
            for text, position in cells:
                parsed = _period_from_token(text)
                if parsed[0] is not None:
                    period, display = _period_label(text)
                    if period:
                        token_cells.append((position, period, display))
            if token_cells and (
                any(re.search(r"\b(?:guidance|outlook|targets?|forecast)\b", hint, re.IGNORECASE) for _ in [0])
                or any(re.search(r"\b(?:guidance|outlook|targets?|forecast)\b", _clean_cell(cell), re.IGNORECASE) for cell in row)
            ):
                header_index = row_index
                period_columns = token_cells
                break
        if header_index is None or not period_columns:
            continue
        period_columns.sort()
        # Emit one snippet per selected period column and data row.
        for row_index in range(header_index + 1, len(rows)):
            row = rows[row_index]
            cells = [(index, _clean_cell(cell)) for index, cell in enumerate(row) if _clean_cell(cell)]
            if not cells:
                continue
            # skip footnote/disclaimer rows
            if cells[0][1].startswith("(") and len(cells) <= 2:
                continue
            for column_index, (position, _period, display) in enumerate(period_columns):
                # Value cell: first non-empty cell at/after the header position.
                value_cells = [(idx, text) for idx, text in cells if idx >= position and _looks_like_value(text)]
                if not value_cells:
                    continue
                value_idx, value = value_cells[0]
                # Label: nearest preceding non-empty cell after the previous period's value cell.
                previous_boundary = period_columns[column_index - 1][0] if column_index > 0 else -1
                label_candidates = [(idx, text) for idx, text in cells if previous_boundary <= idx < value_idx and re.search(r"[A-Za-z]{2,}", text)]
                if not label_candidates:
                    # Side-by-side layout: label may be the cell immediately before value.
                    label_candidates = [(idx, text) for idx, text in cells if idx < value_idx and re.search(r"[A-Za-z]{2,}", text)]
                if not label_candidates:
                    continue
                _, label = max(label_candidates, key=lambda pair: pair[0])
                if re.search(r"\b(?:prior|previous|actual|historical)\b", label, re.IGNORECASE):
                    continue
                if re.search(r"^\s*(?:three|six|nine|year|quarter)\b", label, re.IGNORECASE):
                    continue
                snippets.append(_snippet(display, label, value))
        # Emit once per table even if multiple rows found.
    # Deduplicate identical snippets while retaining source order.
    seen: set[str] = set()
    unique = []
    for snippet in snippets:
        if snippet not in seen:
            seen.add(snippet)
            unique.append(snippet)
    return unique
