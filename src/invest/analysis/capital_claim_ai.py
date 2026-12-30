"""Bounded AI locator for unresolved consolidated capital claims (ai_optimization.md section 3.1).

The model is asked only to *locate* exact spans in excerpts taken from the issuer filing already
selected for the package. It has no authority to write observations: trusted code re-derives the
claim, balance-date column, consolidated scope, currency and scale from the selected filing text
itself and applies an observation only when every strict check passes. An omitted figure is never
treated as zero and a dash/blank cell is never treated as zero: zero is accepted only from an
explicit numeric ``0`` cell attached to the balance-date column. Currency likewise must be
explicitly stated in the filing text (an ISO code or an unambiguous currency name); a bare ``$``
is ambiguous across issuers and is not currency evidence. Issuer binding is proven from the
selected filing's own text/metadata, never from the model's echoed identifiers alone (echoes are
only consistency-checked). Values may come only from structurally bounded numeric cells of a
complete table row aligned to the header date columns; note-reference numbers, label dates,
truncated rows and narrative spans fail closed.

Scope is intentionally narrow: only ``minority_interest`` (the consolidated noncontrolling claim
owed to outside holders in consolidated subsidiaries) is supported. Other priority claims are
deferred rather than guessed, and a span describing the issuer's own minority *investment* in
another entity/company is rejected as an inverted (asset-side) interest.
"""

# pylint: disable=too-many-return-statements,too-many-branches,too-many-statements

from __future__ import annotations

import json
import re
from datetime import date, datetime
from typing import Any

ROLE = "capital_claim_locator"
PROMPT_VERSION = "capital_claim_locator_v2"
MAX_OUTPUT_TOKENS = 700
SUPPORTED_CAPITAL_CLAIMS: tuple[str, ...] = ("minority_interest",)

MAX_EXCERPTS = 3
_MAX_EXCERPT_CHARS = 1800
_MAX_QUOTE_CHARS = 800

_CLAIM_DEFINITIONS: dict[str, str] = {
    "minority_interest": (
        "The consolidated noncontrolling-interest claim (equity owed to outside holders in the "
        "issuer's consolidated subsidiaries, presented in consolidated equity/the consolidated "
        "balance sheet). This is NOT the issuer's own minority investment/stake in another "
        "entity or company (that is an asset), NOT redeemable/mezzanine/temporary equity, and "
        "NOT income attributable to noncontrolling interests."
    ),
}

_NCI_TERM = re.compile(
    r"non-?controlling\s+(?:interests?|shareholders?|stockholders?|ownership|equity)"
    r"|\bminority\s+(?:interests?|shareholders?|stockholders?)\b"
    r"|\bNCI\b"
    r"|redeemable\s+(?:non-?controlling|minority)\s+(?:interests?|equity)",
    re.IGNORECASE,
)
_MONTHS = (
    "January|February|March|April|May|June|July|August|September|October|November|December"
)
_DATE_RE = re.compile(
    rf"\b(?:\d{{4}}-\d{{2}}-\d{{2}}|(?:{_MONTHS})\s+\d{{1,2}},\s*\d{{4}})\b"
)
_EM_DASH = "\u2014"
_EN_DASH = "\u2013"
_DASH_TOKENS = {_EM_DASH, _EN_DASH, "-"}
_CELL_TOKEN_RE = re.compile(r"\(?-?\d[\d,]*(?:\.\d+)?\)?|(?<=\s)[" + _EM_DASH + _EN_DASH + r"](?=\s)|(?<=\s)-(?=\s)")
_CURRENCY_CODE_RE = re.compile(r"\b(USD|EUR|GBP|JPY|CHF|CAD|AUD|NZD)\b")

_SCALE_PHRASES: dict[str, re.Pattern[str]] = {
    "millions": re.compile(r"\bin\s+millions\b", re.IGNORECASE),
    "thousands": re.compile(r"\bin\s+thousands\b", re.IGNORECASE),
    "billions": re.compile(r"\bin\s+billions\b", re.IGNORECASE),
    "actuals": re.compile(r"\bin\s+actual\s+dollars\b|\bin\s+actuals\b", re.IGNORECASE),
}
_SCALE_FACTORS: dict[str, float] = {
    "millions": 1.0,
    "thousands": 0.001,
    "billions": 1000.0,
    "actuals": 0.000001,
}
_NARRATIVE_SCALE_RE = re.compile(r"\d[\d,]*(?:\.\d+)?\s*(million|billion|thousand)s?\b", re.IGNORECASE)

# Issuer-as-holder spans describe an investment asset in another entity, the inverse of the
# consolidated claim owed to outside holders. Any such pattern defeats consolidation-scope proof.
_INVERTED_PATTERNS = (
    re.compile(
        r"\b(?:hold|holds|held|own|owns|owned|acquired|investment)\b[^.;]{0,180}?"
        r"\b(?:minority|non-?controlling)\s+interests?\s+in\s+(?:an?\s+|the\s+)?"
        r"(?:entity|compan\w+|third[- ]party|affiliate|joint\s+venture|partnership)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:minority|non-?controlling)\s+(?:interests?|stake)\s+in\s+(?:an?\s+)?"
        r"(?:entity|third[- ]party)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\binterest\s+in\s+(?:an?\s+)?(?:entity|third[- ]party\s+\w+)\b", re.IGNORECASE),
)
_CONFLICTING_TERMS = (
    re.compile(r"redeemable\s+(?:non-?controlling|minority)\s+(?:interests?|equity)", re.IGNORECASE),
    re.compile(r"\bmezzanine\s+equity\b", re.IGNORECASE),
    re.compile(r"\btemporary\s+equity\b", re.IGNORECASE),
    re.compile(r"redeemable\s+(?:preferred|preference)\s+(?:stock|shares?)", re.IGNORECASE),
)
_NONCONSOLIDATED_MARKERS = (
    re.compile(r"\bparent[- ]only\b", re.IGNORECASE),
    re.compile(r"\bnon[- ]?consolidated\b", re.IGNORECASE),
    re.compile(r"\bnot\s+consolidated\b", re.IGNORECASE),
    re.compile(r"\bstandalone\s+(?:basis|statements?)\b", re.IGNORECASE),
)
# Explicit currency evidence only. A bare "$" (or "€"/"£"/"¥" alone) is not listed: symbols are
# shared across currencies, so the filing must state an ISO code or an unambiguous currency name.
_CURRENCY_MARKERS: dict[str, tuple[str, ...]] = {
    "USD": ("USD", "u.s. dollars", "us dollars", "united states dollars"),
    "EUR": ("EUR", "euros", "euro"),
    "GBP": ("GBP", "pound sterling", "pounds sterling"),
    "JPY": ("JPY", "japanese yen"),
    "CHF": ("CHF", "swiss franc", "swiss francs"),
    "CAD": ("CAD", "canadian dollar", "canadian dollars"),
    "AUD": ("AUD", "australian dollar", "australian dollars"),
    "NZD": ("NZD", "new zealand dollar", "new zealand dollars"),
}
_UNRESOLVED_SKIP_STATUSES = {
    "verified",
    "verified_zero",
    "explicitly_zero",
    "independently_derived",
    "directly_verified",
    "conflicting",
}


def _squash(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _parse_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = _squash(value)
    if not text:
        return None
    iso = re.match(r"^(\d{4}-\d{2}-\d{2})", text)
    if iso:
        try:
            return date.fromisoformat(iso.group(1))
        except ValueError:
            return None
    for fmt in ("%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _norm_cik(value: Any) -> str:
    digits = re.sub(r"\D", "", str(value or ""))
    return digits.lstrip("0")


def _norm_name(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


def _norm_accession(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


def _issuer_identity_evidence(plain_text: str, issuer: dict, filing: dict) -> tuple[bool, str | None]:
    """Independent issuer binding from the selected filing's own text (never the model's echo).

    Returns ``(True, kind)`` when the expected issuer name, ticker, or CIK is evidenced in the
    filing text itself (cover/identity region). Model-supplied identifiers are only
    consistency-checked later; they cannot create the binding.
    """
    prefix = plain_text[:60000]
    normalized_prefix = _norm_name(prefix)
    for name in (issuer.get("name"), filing.get("name"), filing.get("company_name"), filing.get("registrant_name")):
        normalized_name = _norm_name(name)
        if normalized_name and normalized_name in normalized_prefix:
            return True, "issuer_name_in_filing_text"
    ticker = _squash(issuer.get("ticker") or filing.get("ticker")).upper()
    if ticker and re.search(rf"\b{re.escape(ticker)}\b", prefix):
        return True, "issuer_ticker_in_filing_text"
    cik_digits = re.sub(r"\D", "", str(issuer.get("cik") or filing.get("cik") or ""))
    if cik_digits and (cik_digits.zfill(10) in prefix or cik_digits.lstrip("0") in prefix):
        return True, "issuer_cik_in_filing_text"
    return False, None


def _date_mentions(text: str) -> list[tuple[date, int, int]]:
    mentions: list[tuple[date, int, int]] = []
    for match in _DATE_RE.finditer(text):
        parsed = _parse_date(match.group(0))
        if parsed is not None:
            mentions.append((parsed, match.start(), match.end()))
    return mentions


def _header_date_group(plain_text: str, pos: int) -> list[date]:
    """Dates of the nearest table-header group immediately before ``pos`` (gaps <=300 chars)."""
    window_start = max(0, pos - 1500)
    mentions = [(d, s - window_start, e - window_start) for d, s, e in _date_mentions(plain_text[window_start:pos])]
    if not mentions:
        return []
    group = [mentions[-1]]
    for mention in reversed(mentions[:-1]):
        gap = group[0][1] - mention[2]
        if gap > 300:
            break
        group.insert(0, mention)
    return [d for d, _s, _e in group]


def _cell_tokens(text: str) -> list[tuple[str, float | None, int]]:
    """Numeric/dash cell tokens in reading order: ``(raw, value_or_None_for_dash, start)``."""
    tokens: list[tuple[str, float | None, int]] = []
    for match in _CELL_TOKEN_RE.finditer(text):
        raw = match.group(0)
        if raw in _DASH_TOKENS:
            tokens.append((raw, None, match.start()))
            continue
        negative = raw.startswith("(") or raw.startswith("-")
        cleaned = raw.strip("()").replace(",", "")
        try:
            value = float(cleaned)
        except ValueError:
            continue
        tokens.append((raw, -value if negative else value, match.start()))
    return tokens


_STRICT_CELL_RE = re.compile(r"\$?\(?-?\d[\d,]*(?:\.\d+)?\)?")
_NOTE_REFERENCE_RE = re.compile(r"\(\s*note\b|\bnote\s+\d+\b|\[\s*\d+\s*\]", re.IGNORECASE)


def _strict_cell_value(field: str) -> tuple[bool, float | None]:
    """Whether a whitespace-delimited field is a structurally bounded numeric row cell.

    Parentheses must balance, so a note reference such as ``(Note`` / ``5)`` is never a cell:
    its ``5`` cannot masquerade as the first column value. A standalone dash is a cell-shaped
    field (it occupies a column for alignment) with value ``None``; it is rejected downstream
    as proof of zero.
    """
    if field in _DASH_TOKENS:
        return True, None
    if field.count("(") != field.count(")"):
        return False, None
    if not _STRICT_CELL_RE.fullmatch(field):
        return False, None
    body = field.removeprefix("$")
    negative = body.startswith("(") or body.startswith("-")
    try:
        magnitude = abs(float(body.strip("()").replace(",", "")))
    except ValueError:
        return False, None
    return True, -magnitude if negative else magnitude


def _strict_row_structure(quote: str) -> tuple[list[tuple[str, int, int]], list[tuple[int, str, float | None, int, int]]]:
    """Split a quote into whitespace fields and its strict numeric cells.

    Returns ``(fields, cells)`` where fields are ``(raw, start, end)`` and cells are
    ``(field_index, raw, value_or_None_for_dash, start, end)`` in reading order.
    """
    fields = [(match.group(0), match.start(), match.end()) for match in re.finditer(r"\S+", quote)]
    cells: list[tuple[int, str, float | None, int, int]] = []
    for index, (field, start, end) in enumerate(fields):
        is_cell, value = _strict_cell_value(field)
        if is_cell:
            cells.append((index, field, value, start, end))
    return fields, cells


def _token_matches_value(token_value: float | None, value_text: str) -> bool:
    wanted = _squash(value_text).strip("$").strip()
    if token_value is None:
        return wanted in _DASH_TOKENS
    if wanted in _DASH_TOKENS:
        return False
    try:
        wanted_value = float(wanted.strip("()").replace(",", ""))
    except ValueError:
        return False
    if wanted.startswith("(") or wanted.startswith("-"):
        wanted_value = -abs(wanted_value)
    return abs(token_value - wanted_value) <= max(1e-9, abs(wanted_value) * 1e-9)


def _detect_scale(plain_text: str, pos: int, quote: str) -> tuple[str | None, float | None]:
    """Scale label/factor evidenced by the filing text around the quote, never by the model."""
    window = plain_text[max(0, pos - 1500) : pos + len(quote) + 200]
    labels = {label for label, pattern in _SCALE_PHRASES.items() if pattern.search(window)}
    if len(labels) > 1:
        return "ambiguous", None
    if labels:
        label = next(iter(labels))
        return label, _SCALE_FACTORS[label]
    narrative = _NARRATIVE_SCALE_RE.search(plain_text[pos : pos + len(quote) + 160])
    if narrative:
        word = narrative.group(1).casefold()
        label = {"million": "millions", "billion": "billions", "thousand": "thousands"}[word]
        return label, _SCALE_FACTORS[label]
    return None, None


def _normalize_scale(value: Any) -> str | None:
    text = _squash(value).casefold()
    text = re.sub(r"^in\s+", "", text).strip()
    aliases = {
        "million": "millions",
        "millions": "millions",
        "m": "millions",
        "thousand": "thousands",
        "thousands": "thousands",
        "billion": "billions",
        "billions": "billions",
        "actual": "actuals",
        "actuals": "actuals",
        "actual dollars": "actuals",
        "units": "actuals",
    }
    return aliases.get(text)


def _currency_text_evidence(window: str, expected: str) -> str | None:
    """Return a rejection reason when the filing text does not evidence ``expected`` currency."""
    codes = set(_CURRENCY_CODE_RE.findall(window))
    foreign = codes - {expected}
    if foreign:
        return "currency_mismatch_with_filing_text"
    markers = _CURRENCY_MARKERS.get(expected, (expected,))
    lowered = window.casefold()
    if any(marker.casefold() in lowered for marker in markers):
        return None
    return "missing_currency_evidence_in_filing_text"


def select_filing_excerpts(plain_text: str, claims: tuple[str, ...] = SUPPORTED_CAPITAL_CLAIMS) -> list[dict]:
    """Deterministically select bounded windows around supported claim terms (selected filing only).

    A window qualifies only when a numeric (or standalone dash) cell token sits near the term.
    Overlapping windows are merged; at most :data:`MAX_EXCERPTS` excerpts are returned, each with
    its character offsets in the squashed filing text so candidate quotes can be bound to the
    exact excerpts that were sent to the model.
    """
    text = _squash(plain_text)
    ranges: list[tuple[int, int, str]] = []
    for claim in claims:
        if claim not in SUPPORTED_CAPITAL_CLAIMS:
            continue
        for match in _NCI_TERM.finditer(text):
            start, end = max(0, match.start() - 900), min(len(text), match.end() + 900)
            near = text[max(0, match.start() - 600) : match.end() + 600]
            if not _cell_tokens(near):
                continue
            ranges.append((start, end, claim))
    ranges.sort()
    merged: list[dict] = []
    for start, end, claim in ranges:
        if merged and start <= merged[-1]["end"] + 200:
            merged[-1]["end"] = max(merged[-1]["end"], end)
            merged[-1]["claims"] = sorted(set(merged[-1]["claims"]) | {claim})
        else:
            merged.append({"start": start, "end": end, "claims": [claim]})
    excerpts: list[dict] = []
    for index, window in enumerate(merged[:MAX_EXCERPTS], start=1):
        start, end = window["start"], window["end"]
        if end - start > _MAX_EXCERPT_CHARS:
            term = _NCI_TERM.search(text[start:end])
            center = start + (term.start() if term else (end - start) // 2)
            start = max(0, center - _MAX_EXCERPT_CHARS // 2)
            end = min(len(text), start + _MAX_EXCERPT_CHARS)
        excerpts.append(
            {
                "excerpt_id": f"excerpt-{index}",
                "claims": window["claims"],
                "start": start,
                "end": end,
                "text": text[start:end],
            }
        )
    return excerpts


_SYSTEM_PROMPT = (
    "You locate exact evidence spans for one unresolved consolidated capital claim. "
    "You do not decide values and you have no authority to write observations. "
    "Copy the quote character-for-character from a supplied excerpt, including the "
    "row label and the numeric cell. Distinguish a consolidated noncontrolling-interest "
    "claim owed to outside holders from the issuer's own minority investment in another "
    "entity or company. Never infer zero from absence or from a dash/blank cell: zero needs an "
    "explicit numeric 0 cell in the quote. A bare $ sign does not establish the currency; rely "
    "only on a currency explicitly stated in the filing text. Use the balance-sheet-date column "
    "only. Return JSON only."
)


def _user_prompt(
    *,
    issuer: dict,
    filing: dict,
    expected_period_end: date,
    reporting_currency: str,
    unresolved_claims: list[str],
    excerpts: list[dict],
) -> str:
    payload = {
        "task": f"Locate exact source spans for unresolved claims: {', '.join(unresolved_claims)}.",
        "claim_definitions": {claim: _CLAIM_DEFINITIONS[claim] for claim in unresolved_claims},
        "issuer": {
            "name": issuer.get("name"),
            "ticker": issuer.get("ticker"),
            "cik": issuer.get("cik"),
        },
        "selected_filing": {
            "form": filing.get("form"),
            "accession": filing.get("accession"),
            "primary_document": filing.get("primary_document"),
            "period_end": expected_period_end.isoformat(),
            "source_url": filing.get("source_url"),
        },
        "expected_balance_date": expected_period_end.isoformat(),
        "reporting_currency": reporting_currency,
        "response_schema": {
            "candidates": [
                {
                    "claim": "minority_interest",
                    "excerpt_id": "excerpt-1",
                    "quote": "exact substring of the excerpt incl. label and numeric cell",
                    "value_text": "cell token exactly as quoted, e.g. 30; for zero use the explicit 0 cell (dash/blank is not zero)",
                    "column_index": "0-based column of the cell among the quoted row cells",
                    "period_end": expected_period_end.isoformat(),
                    "scope": "consolidated",
                    "currency": reporting_currency,
                    "scale": "millions|thousands|billions as stated in the filing text",
                    "issuer_cik": "echo the issuer CIK above",
                    "ticker": "echo the ticker above",
                    "accession": "echo the selected filing accession above",
                }
            ],
            "refusal": False,
        },
        "rules": [
            (
                "quote must be an exact substring of one excerpt; include the table header dates "
                "in the quote only if they are part of the same excerpt row context"
            ),
            "choose the cell under the expected balance date; column_index counts quoted row cells",
            (
                "quote the complete row: the row label followed by every column cell in order; "
                "do not include note references, dates, or extra labels inside the row quote"
            ),
            "a dash or blank cell is not a zero: only an explicit numeric 0 cell supports zero",
            "currency must be explicitly stated in the filing text; a bare $ is ambiguous",
            "return an empty candidates list rather than guessing",
        ],
        "excerpts": [{"excerpt_id": item["excerpt_id"], "text": item["text"]} for item in excerpts],
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _light_schema_validate(payload: Any) -> None:
    if not isinstance(payload, dict):
        raise ValueError("capital claim locator payload must be an object")
    candidates = payload.get("candidates", [])
    if candidates is not None and not isinstance(candidates, list):
        raise ValueError("capital claim locator candidates must be a list")
    for candidate in candidates or []:
        if not isinstance(candidate, dict):
            raise ValueError("capital claim locator candidate must be an object")


def _call_locator(ai_client: Any, system: str, user: str, *, ticker: str | None) -> Any:
    """One bounded role call through the shared ``call_chat_json`` compatibility wrapper."""
    from ..company.ai import call_chat_json, result_cache_allowed_for  # pylint: disable=import-outside-toplevel

    return call_chat_json(
        ai_client,
        ROLE,
        system,
        user,
        max_output_tokens=MAX_OUTPUT_TOKENS,
        prompt_version=PROMPT_VERSION,
        validate=_light_schema_validate,
        use_result_cache=result_cache_allowed_for(ai_client),
        stage="capital_claim_recovery",
        ticker=ticker or None,
    )


def _implied_nci_conflict(targets: list[dict], value_m: float) -> bool:
    """True when reported equity subtotals imply a materially different NCI (no write allowed)."""
    for target in targets:
        total = target.get("equity_including_nci")
        parent = target.get("stockholders_equity") if target.get("stockholders_equity") is not None else target.get("equity")
        if not isinstance(total, (int, float)) or isinstance(total, bool):
            continue
        if not isinstance(parent, (int, float)) or isinstance(parent, bool):
            continue
        if any(
            isinstance(target.get(key), (int, float)) and not isinstance(target.get(key), bool) and float(target[key]) != 0.0
            for key in ("redeemable_noncontrolling_interest", "temporary_equity", "mezzanine_equity")
        ):
            continue
        implied = float(total) - float(parent)
        tolerance = max(1.0, 0.005 * max(abs(float(total)), abs(float(parent))))
        # Every live target must agree: a conflict in any one target rejects the candidate,
        # even when an earlier target's subtotals happen to agree with it.
        if abs(value_m - implied) > tolerance:
            return True
    return False


def _evaluate_at_occurrence(
    *,
    plain_text: str,
    quote: str,
    pos: int,
    candidate: dict,
    expected_period_end: date,
    expected_currency: str,
    column_index: int | None,
    detected_scale: str | None,
    scale_factor: float | None,
) -> tuple[float | None, list[str], dict]:
    reasons: list[str] = []
    scope_window = plain_text[max(0, pos - 900) : pos + len(quote) + 500]
    if any(pattern.search(scope_window) for pattern in _INVERTED_PATTERNS):
        reasons.append("investment_in_other_entity_not_consolidated_nci")
    elif "consolidated" not in plain_text[max(0, pos - 1500) : pos + len(quote) + 500].casefold():
        reasons.append("missing_consolidated_scope_evidence")
    if any(pattern.search(scope_window) for pattern in _CONFLICTING_TERMS):
        reasons.append("conflicting_redeemable_mezzanine_terminology")
    near_window = plain_text[max(0, pos - 400) : pos + len(quote) + 300]
    if any(pattern.search(near_window) for pattern in _NONCONSOLIDATED_MARKERS):
        reasons.append("nonconsolidated_or_parent_only_scope")
    if "attributable" in near_window.casefold():
        reasons.append("income_attribution_not_balance_sheet_claim")

    value_text = str(candidate.get("value_text"))
    # Only structurally bounded numeric row cells may support a value. The quote must be a
    # complete table row: a digit-free claim-term label followed by trailing contiguous strict
    # cells whose count exactly matches the header date columns. Note-reference numbers,
    # dates or other numeric tokens inside the label, non-cell fields after the first cell,
    # truncated rows (cell/header column mismatch) and narrative spans all fail closed.
    fields, strict_cells = _strict_row_structure(quote)
    matched_token: tuple[str, float | None, int] | None = None
    mode: str | None = None
    header_group = _header_date_group(plain_text, pos)
    if _NOTE_REFERENCE_RE.search(quote):
        reasons.append("note_reference_in_row_quote")
    first_cell_index = strict_cells[0][0] if strict_cells else None
    label_fields = [field for field, _s, _e in fields[:first_cell_index]] if first_cell_index is not None else []
    if strict_cells:
        if any(any(character.isdigit() for character in field) for field in label_fields):
            reasons.append("ambiguous_numeric_token_in_row_label")
        if not _NCI_TERM.search(" ".join(label_fields)):
            reasons.append("row_label_missing_claim_term")
    else:
        reasons.append("no_structurally_bounded_numeric_row_cell")
    if header_group:
        if strict_cells and first_cell_index is not None:
            cell_indexes = [index for index, _raw, _value, _s, _e in strict_cells]
            if cell_indexes != list(range(first_cell_index, len(fields))):
                reasons.append("non_cell_field_after_first_row_cell")
            if len(strict_cells) != len(header_group):
                reasons.append("truncated_or_misaligned_row_cells_vs_header_columns")
        effective_column = column_index
        if effective_column is None and len(header_group) == 1 and len(strict_cells) == 1:
            effective_column = 0
        if effective_column is None:
            reasons.append("ambiguous_period_column_index_required")
        elif not 0 <= effective_column < len(header_group):
            reasons.append("column_index_out_of_header_range")
        elif header_group[effective_column] != expected_period_end:
            reasons.append("stale_or_other_period_column")
        elif effective_column >= len(strict_cells):
            reasons.append("value_not_at_claimed_column")
        elif not _token_matches_value(strict_cells[effective_column][2], value_text):
            reasons.append("value_text_not_at_claimed_column_cell")
        else:
            _index, raw, cell_value, start, _end = strict_cells[effective_column]
            matched_token = (raw, cell_value, start)
            mode = "table_column"
    else:
        # No table header above the span: a narrative mention cannot prove which period or
        # column a number belongs to, so it fails closed rather than guessing an as-of date.
        reasons.append("missing_table_header_for_structurally_bounded_row")

    if detected_scale is None:
        reasons.append("ambiguous_or_missing_scale_in_filing_text")
    elif detected_scale == "ambiguous":
        reasons.append("ambiguous_scale_in_filing_text")
    currency_window = plain_text[max(0, pos - 2000) : pos + len(quote) + 300]
    currency_reason = _currency_text_evidence(currency_window, expected_currency)
    if currency_reason:
        reasons.append(currency_reason)

    value_m: float | None = None
    if matched_token is not None:
        _raw, token_value, _start = matched_token
        if token_value is None:
            # A dash occupies a table column but proves nothing numeric: without an explicit
            # filing convention verified in the span it is not a zero, so the claim stays
            # unresolved. Only an explicit numeric 0 cell (token_value == 0.0) can verify zero.
            reasons.append("dash_cell_is_not_explicit_zero")
        elif token_value < 0:
            reasons.append("negative_claim_value_rejected")
        elif scale_factor is not None and not reasons:
            value_m = token_value * scale_factor
    meta = {
        "mode": mode,
        "column_index": column_index,
        "period_end": expected_period_end.isoformat(),
        "scale": detected_scale,
        "quote": quote,
    }
    return value_m, reasons, meta


def _verify_candidate(
    candidate: Any,
    *,
    plain_text: str,
    excerpts: list[dict],
    filing: dict,
    issuer: dict,
    expected_period_end: date,
    expected_currency: str,
    targets: list[dict],
) -> tuple[str | None, float | None, list[str], dict]:
    """Return ``(claim, value_m, reasons, meta)``; ``value_m`` is set only on full verification."""
    if not isinstance(candidate, dict):
        return None, None, ["malformed_candidate"], {}
    claim = _squash(candidate.get("claim") or candidate.get("canonical_claim"))
    reasons: list[str] = []
    if claim not in SUPPORTED_CAPITAL_CLAIMS:
        reasons.append("unsupported_claim_type_not_in_bounded_scope")
    quote = _squash(candidate.get("quote") or candidate.get("text"))
    if not quote:
        reasons.append("missing_exact_quote")
    elif len(quote) > _MAX_QUOTE_CHARS:
        reasons.append("quote_exceeds_bound")
    value_text_raw = candidate.get("value_text")
    if value_text_raw is None or (isinstance(value_text_raw, str) and not value_text_raw.strip()):
        reasons.append("missing_explicit_value_text_absence_is_not_zero")
    period_end = _parse_date(candidate.get("period_end"))
    if period_end is None:
        reasons.append("missing_period_end")
    elif period_end != expected_period_end:
        reasons.append("candidate_period_end_not_balance_date")
    currency = _squash(candidate.get("currency")).upper()
    if not currency:
        reasons.append("missing_currency")
    elif currency != expected_currency:
        reasons.append("currency_mismatch_expected_reporting_currency")
    claimed_scale = _normalize_scale(candidate.get("scale"))
    if claimed_scale is None:
        reasons.append("missing_or_unknown_scale")
    scope = _squash(candidate.get("scope")).casefold()
    if not scope:
        reasons.append("missing_scope")
    elif scope != "consolidated":
        reasons.append("nonconsolidated_scope_claimed_by_model")
    column_index_raw = candidate.get("column_index")
    column_index: int | None = None
    if column_index_raw is not None:
        if isinstance(column_index_raw, bool) or not isinstance(column_index_raw, int):
            reasons.append("invalid_column_index")
        else:
            column_index = column_index_raw

    # Model-echoed identifiers are consistency checks only; the binding itself was proven from
    # the selected filing text/metadata before the call (see recover_capital_claims_with_ai).
    expected_cik = _norm_cik(issuer.get("cik") or filing.get("cik"))
    candidate_cik = _norm_cik(candidate.get("issuer_cik") or candidate.get("cik"))
    if candidate_cik and expected_cik and candidate_cik != expected_cik:
        reasons.append("issuer_cik_mismatch_selected_filing")
    expected_ticker = _squash(issuer.get("ticker")).upper()
    candidate_ticker = _squash(candidate.get("ticker")).upper()
    if candidate_ticker and expected_ticker and candidate_ticker != expected_ticker:
        reasons.append("issuer_ticker_mismatch_selected_filing")
    expected_name = _norm_name(issuer.get("name"))
    candidate_name = _norm_name(candidate.get("issuer") or candidate.get("issuer_name") or candidate.get("name"))
    if candidate_name and expected_name and candidate_name != expected_name and expected_name not in candidate_name and candidate_name not in expected_name:
        reasons.append("issuer_name_mismatch_selected_filing")
    expected_accession = _norm_accession(filing.get("accession"))
    candidate_accession = _norm_accession(candidate.get("accession"))
    if candidate_accession and expected_accession and candidate_accession != expected_accession:
        reasons.append("selected_filing_accession_mismatch")

    excerpt_by_id = {item["excerpt_id"]: item for item in excerpts}
    excerpt_id = _squash(candidate.get("excerpt_id"))
    containing = [item for item in excerpts if quote and quote in item["text"]]
    if quote:
        if excerpt_id:
            named = excerpt_by_id.get(excerpt_id)
            if named is None or quote not in named["text"]:
                reasons.append("quote_not_in_named_excerpt")
        elif not containing:
            reasons.append("quote_not_in_supplied_excerpts")
    if reasons:
        return claim or None, None, reasons, {"quote": quote[:300]}

    detected_scale, scale_factor = _detect_scale(plain_text, plain_text.find(quote), quote)
    if claimed_scale is not None and detected_scale not in (None, "ambiguous") and claimed_scale != detected_scale:
        reasons.append("scale_mismatch_with_filing_text")

    occurrences = [
        match.start()
        for match in re.finditer(re.escape(quote), plain_text)
        if any(item["start"] <= match.start() and match.end() <= item["end"] for item in excerpts)
    ]
    if not occurrences:
        return claim, None, ["quote_not_in_selected_filing_excerpt"], {"quote": quote[:300]}

    evaluations: list[tuple[float | None, list[str], dict]] = []
    for pos in occurrences[:5]:
        detected_scale, scale_factor = _detect_scale(plain_text, pos, quote)
        if claimed_scale is not None and detected_scale not in (None, "ambiguous") and claimed_scale != detected_scale:
            evaluations.append((None, ["scale_mismatch_with_filing_text"], {"quote": quote}))
            continue
        evaluations.append(
            _evaluate_at_occurrence(
                plain_text=plain_text,
                quote=quote,
                pos=pos,
                candidate=candidate,
                expected_period_end=expected_period_end,
                expected_currency=expected_currency,
                column_index=column_index,
                detected_scale=detected_scale,
                scale_factor=scale_factor,
            )
        )
    accepted = [(value, meta) for value, reasons_at, meta in evaluations if not reasons_at and value is not None]
    if not accepted:
        first_reasons = evaluations[0][1] if evaluations else ["verification_failed"]
        return claim, None, first_reasons, {"quote": quote[:300]}
    distinct: list[float] = []
    for value, _meta in accepted:
        if not any(abs(value - seen) <= max(0.5, 0.001 * max(abs(value), abs(seen))) for seen in distinct):
            distinct.append(value)
    if len(distinct) > 1:
        return claim, None, ["conflicting_verified_occurrences"], {"quote": quote[:300]}
    value_m, meta = accepted[0]
    assert value_m is not None  # narrowed by the accepted filter above
    if _implied_nci_conflict(targets, value_m):
        return claim, None, ["conflicting_with_reported_equity_subtotals"], {"quote": quote[:300]}
    matched_excerpt = next((item for item in containing if plain_text.find(quote) >= item["start"]), containing[0])
    meta = {**meta, "excerpt_id": matched_excerpt["excerpt_id"]}
    return claim, value_m, [], meta


def _target_status(target: dict, claim: str) -> str:
    statuses = target.get("claim_statuses") if isinstance(target.get("claim_statuses"), dict) else {}
    evidence = target.get("claim_evidence") if isinstance(target.get("claim_evidence"), dict) else {}
    record = evidence.get(claim) if isinstance(evidence.get(claim), dict) else {}
    return str(record.get("status") or statuses.get(claim) or "")


def _apply_accepted(targets: list[dict], claim: str, value_m: float, record: dict) -> tuple[int, list[str]]:
    """Write an accepted observation only into targets that are still unresolved for ``claim``."""
    applied = 0
    skipped: list[str] = []
    for target in targets:
        if not isinstance(target, dict):
            continue
        existing_value = target.get(claim)
        existing_status = _target_status(target, claim)
        if existing_value is not None or existing_status in _UNRESOLVED_SKIP_STATUSES:
            skipped.append("existing_verified_or_conflicting_observation_not_modified")
            continue
        target[claim] = float(value_m)
        target.setdefault("claim_statuses", {})[claim] = record["status"]
        target.setdefault("claim_evidence", {})[claim] = dict(record)
        applied += 1
    return applied, skipped


def recover_capital_claims_with_ai(
    *,
    ai_client: Any,
    plain_text: str,
    filing: dict,
    issuer: dict,
    expected_period_end: Any,
    reporting_currency: Any,
    cutoff: Any,
    unresolved_claims: list[str],
    targets: list[dict],
) -> dict:
    """Attempt one bounded locator call for unresolved supported claims; mutate only on acceptance.

    ``filing``/``plain_text`` must come from the single filing selected for the package (the
    caller resolves the cached body); ``targets`` are the caller's live actuals dicts. Returns an
    audit dict. Every refusal, failure and rejection leaves ``targets`` unchanged.
    """
    filing = filing if isinstance(filing, dict) else {}
    issuer = issuer if isinstance(issuer, dict) else {}
    targets = [target for target in targets if isinstance(target, dict)]
    supported_unresolved = [claim for claim in (unresolved_claims or []) if claim in SUPPORTED_CAPITAL_CLAIMS]
    audit: dict = {
        "attempted": False,
        "status": "not_started",
        "calls": 0,
        "role": ROLE,
        "prompt_version": PROMPT_VERSION,
        "unresolved_supported_claims": supported_unresolved,
        "selected_filing": {
            "form": filing.get("form"),
            "accession": filing.get("accession"),
            "primary_document": filing.get("primary_document"),
            "period_end": filing.get("report_date") or filing.get("period_end"),
            "source_url": filing.get("source_url"),
        },
        "excerpt_ids": [],
        "issuer_binding": {"evidenced_in_filing_text": False, "evidence": None},
        "accepted": [],
        "rejected": [],
        "notes": [],
    }
    if not supported_unresolved:
        audit["status"] = "skipped_no_unresolved_supported_claims"
        return audit
    if ai_client is None:
        audit["status"] = "skipped_no_ai_client"
        return audit
    expected_date = _parse_date(expected_period_end)
    if expected_date is None:
        audit["status"] = "skipped_missing_expected_balance_date"
        return audit
    expected_currency = _squash(reporting_currency).upper()
    if not expected_currency:
        audit["status"] = "skipped_missing_reporting_currency"
        return audit
    filing_period = _parse_date(filing.get("report_date") or filing.get("period_end"))
    if filing_period is not None and filing_period != expected_date:
        audit["status"] = "skipped_selected_filing_period_mismatch"
        return audit
    filed_date = _parse_date(filing.get("filing_date") or filing.get("filed") or filing.get("accepted_at"))
    cutoff_date = _parse_date(cutoff)
    if filed_date is not None and cutoff_date is not None and filed_date > cutoff_date:
        audit["status"] = "skipped_selected_filing_after_cutoff"
        return audit

    text = _squash(plain_text)
    excerpts = select_filing_excerpts(text, tuple(supported_unresolved))
    audit["excerpt_ids"] = [item["excerpt_id"] for item in excerpts]
    if not excerpts:
        audit["status"] = "skipped_no_matching_cached_filing_excerpts"
        return audit

    # Issuer binding must be proven from filing metadata/text, not from identifiers the model
    # echoes back. A CIK disagreement between issuer and filing metadata, or the absence of any
    # expected issuer identifier in the selected filing text, means no locator call is made.
    issuer_cik = _norm_cik(issuer.get("cik"))
    filing_cik = _norm_cik(filing.get("cik"))
    if issuer_cik and filing_cik and issuer_cik != filing_cik:
        audit["status"] = "skipped_issuer_binding_mismatch"
        return audit
    evidenced, evidence_kind = _issuer_identity_evidence(text, issuer, filing)
    audit["issuer_binding"] = {"evidenced_in_filing_text": evidenced, "evidence": evidence_kind}
    if not evidenced:
        audit["status"] = "skipped_issuer_identity_not_evidenced_in_filing_text"
        return audit

    user = _user_prompt(
        issuer=issuer,
        filing=filing,
        expected_period_end=expected_date,
        reporting_currency=expected_currency,
        unresolved_claims=supported_unresolved,
        excerpts=excerpts,
    )
    audit["attempted"] = True
    audit["calls"] = 1
    try:
        payload = _call_locator(ai_client, _SYSTEM_PROMPT, user, ticker=str(issuer.get("ticker") or "") or None)
    except Exception as exc:  # pylint: disable=broad-exception-caught
        audit["status"] = f"failed:{type(exc).__name__}"
        audit["notes"].append("locator call failed; deterministic observations unchanged")
        return audit
    if not isinstance(payload, dict):
        audit["status"] = "malformed_payload_unchanged"
        audit["rejected"].append({"claim": None, "reasons": ["malformed_payload_not_object"]})
        return audit
    if payload.get("refusal") is True:
        audit["status"] = "refused_unchanged"
        return audit
    candidates = payload.get("candidates")
    if candidates is None:
        candidates = []
    if not isinstance(candidates, list):
        audit["status"] = "malformed_payload_unchanged"
        audit["rejected"].append({"claim": None, "reasons": ["malformed_candidates_not_list"]})
        return audit
    if not candidates:
        audit["status"] = "no_candidates_unchanged"
        return audit

    accepted_by_claim: dict[str, list[tuple[float, dict]]] = {}
    for candidate in candidates:
        claim, value_m, reasons, meta = _verify_candidate(
            candidate,
            plain_text=text,
            excerpts=excerpts,
            filing=filing,
            issuer=issuer,
            expected_period_end=expected_date,
            expected_currency=expected_currency,
            targets=targets,
        )
        if value_m is None or reasons:
            audit["rejected"].append(
                {
                    "claim": claim,
                    "reasons": reasons or ["verification_failed"],
                    "quote": str(meta.get("quote") or "")[:300] or None,
                }
            )
            continue
        accepted_by_claim.setdefault(str(claim), []).append((value_m, meta))

    for claim, accepted_rows in accepted_by_claim.items():
        distinct: list[float] = []
        for value, _meta in accepted_rows:
            if not any(abs(value - seen) <= max(0.5, 0.001 * max(abs(value), abs(seen))) for seen in distinct):
                distinct.append(value)
        if len(distinct) > 1:
            audit["rejected"].append({"claim": claim, "reasons": ["conflicting_verified_candidates"], "quote": None})
            continue
        value_m, meta = accepted_rows[0]
        source_url = filing.get("source_url")
        locator = (
            f"{source_url}#{claim}"
            if source_url
            else f"{filing.get('accession')}/{filing.get('primary_document')}"
        )
        record = {
            "status": "verified_zero" if value_m == 0.0 else "directly_verified",
            "basis": (
                "AI located an exact consolidated balance-sheet span in the selected issuer filing; "
                "deterministic verification confirmed selected-filing/issuer binding, balance-date "
                "column, consolidated scope, explicitly stated currency and scale, explicit-cell value and absence of "
                "conflicting terminology; the value is parsed from the quoted cell, not trusted "
                "from the model"
            ),
            "snippet": str(meta.get("quote") or "")[:600],
            "quote": str(meta.get("quote") or "")[:_MAX_QUOTE_CHARS],
            "source": "ai_capital_claim_locator_verified_filing_span",
            "value_m": float(value_m),
            "period_end": expected_date.isoformat(),
            "currency": expected_currency,
            "scale": meta.get("scale"),
            "accession": filing.get("accession"),
            "form": filing.get("form"),
            "document": filing.get("primary_document"),
            "source_url": source_url,
            "locator": locator,
            "excerpt_id": meta.get("excerpt_id"),
            "column_index": meta.get("column_index"),
            "verification_mode": meta.get("mode"),
            "ai_role": ROLE,
            "prompt_version": PROMPT_VERSION,
        }
        applied, skipped = _apply_accepted(targets, claim, value_m, record)
        if applied:
            audit["accepted"].append(
                {
                    "claim": claim,
                    "value_m": float(value_m),
                    "period_end": expected_date.isoformat(),
                    "applied_targets": applied,
                    "excerpt_id": meta.get("excerpt_id"),
                    "quote": str(meta.get("quote") or "")[:300],
                }
            )
        if skipped:
            audit["rejected"].append(
                {"claim": claim, "reasons": sorted(set(skipped)), "quote": str(meta.get("quote") or "")[:300]}
            )
    audit["status"] = "accepted" if audit["accepted"] else "rejected_all_unchanged"
    return audit


__all__ = [
    "MAX_OUTPUT_TOKENS",
    "PROMPT_VERSION",
    "ROLE",
    "SUPPORTED_CAPITAL_CLAIMS",
    "recover_capital_claims_with_ai",
    "select_filing_excerpts",
]
