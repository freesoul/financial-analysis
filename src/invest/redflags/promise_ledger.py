"""Milestone 7.2E-E2 — automatic management promise ledger from real disclosures.

Builds the historical commitment ledger (:mod:`redflags.ledger`) from actual disclosures and
actual results, not hand-entered data:

* **Extraction** — deterministic parsing of filing/press-release excerpts for quantitative
  guidance ("we expect revenue growth of 10-12%", "full-year capex of $12 billion",
  "operating margin of about 30%"), with the *original publication date* attached so the
  commitment is point-in-time.
* **Matching** — each commitment is matched against the realised metric for its forecast
  period taken from the canonical metric history (already in the red-flag context). Only
  comparable period/currency/definition pairs are evaluated; the rest are refused (never
  assumed hit or miss).
* **Revisions, definition changes, deadlines, abandonment, external shocks** — parsed from
  later disclosures for the same metric/period and attached as revisions so repeated
  revisions of one commitment count once (:mod:`ledger` semantics).
* **Point-in-time selection** — :func:`build_ledger_inputs` accepts an ``as_of`` cutoff and
  never uses a disclosure, revision or actual published after it, preventing hindsight
  leakage.

The module never fabricates a value: when a disclosure cannot be parsed confidently it is
recorded as an extraction limitation, not as a commitment.

Extraction is deliberately conservative: only explicit numeric guidance phrases are used. AI
extraction (7.2E-H) may add qualitative promise discovery on top, but the deterministic
ledger stays authoritative for anything it can parse.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, too-many-boolean-expressions, invalid-name, redefined-outer-name, chained-comparison, unused-argument, line-too-long, too-many-return-statements

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime

from ..analysis.evidence_scope import SUBJECT, classify_evidence_scope, subject_evidence
from .ledger import accounting_basis_compatible, evaluate_commitments, normalise_accounting_basis

# Guidance phrases -> (metric key, period kind). Metric keys are the canonical context keys
# used by the presentation layer; ledger metrics are named per the ledger contract
# (revenue_growth, operating_income_growth, operating_margin, capex, revenue, eps, fcf,
# operating_cash_flow, operating_income). Specific patterns come before the generic ones so a
# consumer iterating the mapping sees "operating income growth" before "operating income".
GUIDANCE_CUES = {
    "revenue_growth": (r"revenue\s+growth|sales\s+growth|top[- ]line\s+growth", "growth"),
    "operating_income_growth": (r"operating\s+(?:income|profit)\s+growth|\bebit\s+growth\b", "growth"),
    "arr_growth": (r"(?:annualized recurring revenue|annualised recurring revenue|\barr\b)\s+growth", "growth"),
    "subscription_revenue_growth": (r"subscription\s+revenue\s+growth", "growth"),
    "current_remaining_performance_obligations_growth": (r"current\s+remaining\s+performance\s+obligations?\s+growth|\bcrpo\b\s+growth", "growth"),
    "remaining_performance_obligations_growth": (r"(?:remaining\s+performance\s+obligations?|\brpo\b)\s+growth", "growth"),
    "bookings_growth": (r"bookings?\s+growth", "growth"),
    "segment_revenue_growth": (r"segment\s+revenues?\s+growth", "growth"),
    "gross_margin": (r"gross\s+margin", "level"),
    "operating_margin": (r"(?:operating\s+)?margin(?:\s+(?:guidance|outlook|target|range))?", "level"),
    "tax_rate": (r"(?:effective\s+)?tax\s+rate", "level"),
    "current_remaining_performance_obligations": (r"current\s+remaining\s+performance\s+obligations?|\bcrpo\b", "absolute"),
    "remaining_performance_obligations": (r"remaining\s+performance\s+obligations?|\brpo\b", "absolute"),
    "arr": (r"\barr\b|annualized recurring revenue|annualised recurring revenue", "absolute"),
    "net_new_arr": (r"net[- ]new\s+(?:arr|annualized recurring revenue|annualised recurring revenue)|(?:arr|annualized recurring revenue|annualised recurring revenue)\s+net[- ]new", "absolute"),
    "subscription_revenue": (r"subscription\s+revenue", "absolute"),
    "segment_revenue": (r"segment\s+revenues?", "absolute"),
    "bookings": (r"\bbookings?\b", "absolute"),
    "diluted_share_count": (r"diluted\s+(?:share\s+count|shares(?:\s+outstanding)?|weighted[- ]average\s+shares)", "absolute"),
    "share_count": (r"share\s+count|shares\s+outstanding|weighted[- ]average\s+shares", "absolute"),
    "fcf": (r"(?:free\s+cash\s+flow|fcf)", "absolute"),
    "operating_cash_flow": (r"(?:operating\s+cash\s+flow|cash\s+flow\s+from\s+operations)", "absolute"),
    "capex": (r"(?:capital\s+expenditures?|capex)", "absolute"),
    "eps": (r"(?:earnings\s+per\s+share|\beps\b)", "absolute"),
    "operating_income": (r"(?:operating\s+(?:income|profit)|\bebit\b)", "absolute"),
    "revenue": (r"(?:net\s+sales|revenue|total\s+revenue)", "absolute"),
}

_FUTURE_CUES = (
    "expect",
    "expects",
    "expected",
    "anticipate",
    "anticipates",
    "guidance",
    "outlook",
    "forecast",
    "target",
    "targets",
    "on track",
    "will report",
    "we plan",
    "we project",
    "full-year",
    "full year",
)
_REVISION_CUES = (
    "raise",
    "raises",
    "raising",
    "raised",
    "lower",
    "lowers",
    "lowering",
    "lowered",
    "cut",
    "cuts",
    "cutting",
    "increased guidance",
    "reduced guidance",
    "update",
    "narrow",
    "narrowing",
    "narrowed",
)
_SHOCK_CUES = ("supply", "tariff", "pandemic", "chip shortage", "recession", "macro", "inflation", "shortage", "geopolitical", "export control", "sanction", "currency", "foreign exchange", "fx")
_ABANDON_CUES = (
    "no longer",
    "withdraw",
    "abandon",
    "discontinue guidance",
    "suspend guidance",
    "suspends guidance",
    "suspended guidance",
    "not providing guidance",
    "no longer provide",
    "no longer provides",
)
_DEFINITION_CUES = ("renamed", "redefine", "redefined", "definition changed", "new definition", "will report", "beginning in fy", "disaggregat", "reclassif")
_RANGE_RE = re.compile(r"(-?\d+(?:\.\d+)?)\s*(?:%|percent)\s*(?:to|-|\u2013|and)\s*(-?\d+(?:\.\d+)?)\s*(?:%|percent)", re.IGNORECASE)
_PCT_RE = re.compile(r"([+-]?(?:\d+(?:\.\d+)?|\.\d+))\s*(?:%|percent\b)", re.IGNORECASE)
_BPS_RE = re.compile(r"([+-]?(?:\d+(?:\.\d+)?|\.\d+))\s*(?:bps|basis\s+points?)\b", re.IGNORECASE)
_PP_RE = re.compile(r"([+-]?(?:\d+(?:\.\d+)?|\.\d+))\s*percentage\s+points?\b", re.IGNORECASE)
_UNIT = r"(billion|million|bn|mn|b|m)"
_CURRENCY = r"[€$£¥]"
_ABS_RE = re.compile(rf"(?:{_CURRENCY})?\s*(-?\d+(?:\.\d+)?)\s*{_UNIT}\b", re.IGNORECASE)
_ABS_RANGE_RE = re.compile(
    rf"(?:between|from|of|approximately|about|around|~)?\s*(?:{_CURRENCY})?\s*(-?\d+(?:\.\d+)?)\s*{_UNIT}?\s*(?:to|-|\u2013|\u2014|and)\s*(?:{_CURRENCY})?\s*(-?\d+(?:\.\d+)?)\s*{_UNIT}\b",
    re.IGNORECASE,
)
_PLAIN_CURRENCY_RANGE_RE = re.compile(rf"(?:{_CURRENCY})\s*(-?\d+(?:\.\d+)?)\s*(?:to|-|\u2013|\u2014|and)\s*(?:{_CURRENCY})?\s*(-?\d+(?:\.\d+)?)\b", re.IGNORECASE)
_PLAIN_CURRENCY_RE = re.compile(rf"(?:{_CURRENCY})\s*(-?\d+(?:\.\d+)?)\b", re.IGNORECASE)
# Backwards-compatible aliases used by EPS parsing paths.
_PLAIN_USD_RANGE_RE = _PLAIN_CURRENCY_RANGE_RE
_PLAIN_USD_RE = _PLAIN_CURRENCY_RE
_MIN_QUALIFIER_RE = re.compile(r"(?:at\s+least|no\s+less\s+than|minimum\s+of)\s*$", re.IGNORECASE)
_MAX_QUALIFIER_RE = re.compile(r"(?:at\s+most|no\s+more\s+than|up\s+to|not\s+more\s+than)\s*$", re.IGNORECASE)
_MIN_SUFFIX_RE = re.compile(r"^\s*(?:\+|or\s+(?:more|greater|higher|better))", re.IGNORECASE)
_MAX_SUFFIX_RE = re.compile(r"^\s*(?:or\s+(?:less|lower)|maximum)", re.IGNORECASE)
_APPROX_QUALIFIER_RE = re.compile(r"(?:about|approximately|around|roughly|near|~)\s*$", re.IGNORECASE)
_BILLION_CUR = re.compile(
    r"(?:revenue|net sales|sales|total revenue|subscription revenue|segment revenue"
    r"|annualized recurring revenue|\barr\b|remaining performance obligations|\brpo\b|bookings"
    r"|capex|capital expenditures|free cash flow|operating cash flow|operating income|earnings per share|\beps\b"
    r"|net income|net earnings|net profit)",
    re.IGNORECASE,
)
# A forward-looking setting keeps the same period basis for the following figures.
_PERIOD_SETTING_RE = re.compile(r"(?:guidance|outlook)\s+(?:for|is)\s+(?:its|the)?\s*(fiscal\s+)?(first|second|third|fourth|[0-9]{4})?[^:]{0,40}?:", re.IGNORECASE)


def _normalise_metric(text: str) -> str | None:
    """Map a sentence to a ledger metric.

    Order matters: revenue *growth* guidance must not be mistaken for absolute revenue (and vice
    versa), operating-income *growth* must not be mistaken for an absolute operating-income target,
    and margin/growth metrics are percentages whereas revenue/capex/fcf are currency.
    """
    label = str(text or "").lower()
    # Specific growth metrics must win over the generic revenue-growth label they contain
    # ("subscription revenue growth" is not generic revenue, "ARR growth" is not revenue).
    if re.search(r"(?:annualized recurring revenue|annualised recurring revenue|\barr\b)\s+growth", label):
        return "arr_growth"
    if re.search(r"subscription\s+revenue\s+growth", label):
        return "subscription_revenue_growth"
    if re.search(r"current\s+remaining\s+performance\s+obligations?\s+growth|\bcrpo\b\s+growth", label):
        return "current_remaining_performance_obligations_growth"
    if re.search(r"(?:remaining\s+performance\s+obligations?|\brpo\b)\s+growth", label):
        return "remaining_performance_obligations_growth"
    if re.search(r"segment\s+revenues?\s+growth", label):
        return "segment_revenue_growth"
    if re.search(r"\bbookings?\s+growth", label):
        return "bookings_growth"
    if re.search(r"revenue\s+growth|sales\s+growth|(?:top|revenue)[- ]line\s+growth", label):
        return "revenue_growth"
    if re.search(r"operating\s+(?:income|profit)\s+growth|\bebit\s+growth\b", label):
        return "operating_income_growth"
    if re.search(r"operating\s+margin", label):
        return "operating_margin"
    if re.search(r"gross\s+margin", label):
        return "gross_margin"
    if re.search(r"(?:effective\s+)?tax\s+rate", label):
        return "tax_rate"
    # "2026 margin guidance includes ..." is operating-margin guidance; gross margin was matched
    # above and must not be reclassified.
    if re.search(r"(?:operating\s+)?margin\s+(?:guidance|outlook|target|range|expectation)|\b(?:operating|profit)\s+margin\b", label):
        return "operating_margin"
    if re.search(r"current\s+remaining\s+performance\s+obligations?|\bcrpo\b", label):
        return "current_remaining_performance_obligations"
    if re.search(r"subscription\s+revenue", label):
        return "subscription_revenue"
    if re.search(r"remaining\s+performance\s+obligations?|\brpo\b", label):
        return "remaining_performance_obligations"
    if re.search(
        r"net[- ]new\s+(?:arr|annualized\s+recurring\s+revenue|annualised\s+recurring\s+revenue)"
        r"|(?:arr|annualized\s+recurring\s+revenue|annualised\s+recurring\s+revenue)\s+net[- ]new",
        label,
    ):
        return "net_new_arr"
    if re.search(r"\barr\b|annualized\s+recurring\s+revenue|annualised\s+recurring\s+revenue", label):
        return "arr"
    if re.search(r"segment\s+revenues?", label):
        return "segment_revenue"
    if re.search(r"diluted\s+(?:share\s+count|shares(?:\s+outstanding)?|weighted[- ]average\s+shares)", label):
        return "diluted_share_count"
    if re.search(r"share\s+count|shares\s+outstanding|weighted[- ]average\s+shares", label):
        return "share_count"
    if re.search(r"\bbookings?\b", label):
        return "bookings"
    if re.search(r"earnings\s+per\s+share|\beps\b", label):
        return "eps"
    if re.search(r"free\s+cash\s+flow|\bfcf\b", label):
        return "fcf"
    if re.search(r"operating\s+cash\s+flow|cash\s+flow\s+from\s+operations", label):
        return "operating_cash_flow"
    if re.search(r"capital\s+expenditures?|\bcapex\b", label):
        return "capex"
    if re.search(r"\bnet\s+(?:income|earnings|profit)\b", label) and not re.search(r"\b(?:growth|grow|grows|growing)\b", label):
        return "net_income"
    if re.search(r"operating\s+(?:income|profit)|\bebit\b", label):
        return "operating_income"
    if re.search(r"\brevenue\b|net\s+sales|total\s+revenue", label):
        return "revenue"
    return None


def _fy_label(raw: str) -> str:
    year = int(raw) if len(raw) == 4 else 2000 + int(raw)
    return f"FY{year}"


_ORDINAL = {"first": 1, "second": 2, "third": 3, "fourth": 4}


def _period_from_text(text: str) -> str | None:
    """Extract a forecast period from a guidance sentence.

    Quarter settings are checked first: "guidance for its fiscal 2027 third quarter" must yield
    Q32027, not FY2027. Annual forms cover "FY2026", "fiscal 2027", "full-year 2027", "for 2026"
    and "2026 margin guidance".
    """
    quarters = (
        (r"(?:fiscal\s+)?(20\d{2})\s+(first|second|third|fourth)\s+quarter", "year_first"),
        (r"(first|second|third|fourth)\s+quarter\s+(?:of\s+)?(?:fiscal\s+|fy\s*)?(20\d{2})", "quarter_first"),
        (r"\bQ([1-4])\s+(?:fiscal\s+)?(20\d{2})\b", "q_first"),
    )
    for pattern, order in quarters:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            if order == "year_first":
                return f"Q{_ORDINAL[match.group(2).lower()]}{match.group(1)}"
            if order == "quarter_first":
                return f"Q{_ORDINAL[match.group(1).lower()]}{match.group(2)}"
            return f"Q{match.group(1)}{match.group(2)}"
    match = re.search(r"\bf[is]?y\s?(\d{2,4})\b", text, re.IGNORECASE)
    if match:
        return _fy_label(match.group(1))
    match = re.search(r"\bfiscal(?:\s+year)?\s+(20\d{2})\b", text, re.IGNORECASE)
    if match:
        return f"FY{match.group(1)}"
    match = re.search(r"\bfull[- ]year\s+(?:of\s+)?(?:the\s+)?(?:fiscal\s+)?(20\d{2})\b", text, re.IGNORECASE)
    if match:
        return f"FY{match.group(1)}"
    match = re.search(r"\b(?:for|in|during|throughout)\s+(?:the\s+)?(?:fiscal\s+|full[- ]year\s+)?(20\d{2})\b", text, re.IGNORECASE)
    if match:
        return f"FY{match.group(1)}"
    match = re.search(r"\b(20\d{2})\s+(?:full[- ]year\s+)?(?:margin\s+|revenue\s+|operating\s+|free\s+cash\s+flow\s+)?(?:guidance|outlook|forecast|target)\b", text, re.IGNORECASE)
    if match:
        return f"FY{match.group(1)}"
    return None


_PCT_METRICS = frozenset(
    {
        "revenue_growth",
        "operating_income_growth",
        "operating_margin",
        "gross_margin",
        "tax_rate",
        "arr_growth",
        "subscription_revenue_growth",
        "remaining_performance_obligations_growth",
        "current_remaining_performance_obligations_growth",
        "bookings_growth",
        "segment_revenue_growth",
    }
)
_CURRENCY_METRICS = frozenset(
    {
        "revenue",
        "capex",
        "fcf",
        "eps",
        "operating_cash_flow",
        "operating_income",
        "arr",
        "net_new_arr",
        "subscription_revenue",
        "remaining_performance_obligations",
        "current_remaining_performance_obligations",
        "bookings",
        "segment_revenue",
        "net_income",
    }
)
_COUNT_METRICS = frozenset({"share_count", "diluted_share_count"})
_GROWTH_BASES = _CURRENCY_METRICS | _COUNT_METRICS


def _bound_around(text: str, start: int, end: int) -> str | None:
    """Return ``min``/``max`` when the number is explicitly one-sided, else ``None``."""
    before = text[max(0, start - 30) : start]
    after = text[end : end + 20]
    if _MIN_QUALIFIER_RE.search(before):
        return "min"
    if _MAX_QUALIFIER_RE.search(before):
        return "max"
    if _MIN_SUFFIX_RE.search(after):
        return "min"
    if _MAX_SUFFIX_RE.search(after):
        return "max"
    return None


def _is_approximate(text: str, start: int) -> bool:
    return bool(_APPROX_QUALIFIER_RE.search(text[max(0, start - 20) : start]))


def _blank_value() -> dict:
    return {"low": None, "high": None, "unit": None, "bound": None, "directional": False}


def _normalise_decimal_commas(text: str) -> str:
    """Convert decimal-comma notation (4,5 / 12,5%) without touching thousands separators."""
    return re.sub(r"(?<=\d),(\d{1,2})(?=\D|$)", r".\1", str(text or ""))


def _parse_guidance_value(text: str, metric: str | None = None) -> dict:
    """Parse a numeric guidance phrase into ``{low, high, unit, bound, directional}``.

    ``pct`` metrics (growth/margin) are fractions; ``m`` values are millions; ``usd`` is used for
    per-share EPS guidance. A one-sided phrase ("20%+", "at least $1 billion") returns the stated
    side only (``high``/``low`` is ``None``, ``bound`` is ``min``/``max``, ``directional`` is True)
    so no unbounded side is fabricated. Approximate phrases ("~30%", "approximately $11 billion")
    are points flagged ``directional`` but keep the stated value on both ends.
    """
    pct_metric = metric in _PCT_METRICS
    currency_metric = metric in _CURRENCY_METRICS
    # Normalise decimal-comma notation ("44,5 billion") without touching thousands separators
    # (three digits after the comma are never a decimal part).
    text = _normalise_decimal_commas(str(text or ""))
    dollar_context = bool(_BILLION_CUR.search(text))
    value = _blank_value()
    if pct_metric:
        pct_range = _RANGE_RE.search(text)
        if pct_range:
            low, high = float(pct_range.group(1)) / 100.0, float(pct_range.group(2)) / 100.0
            return {**value, "low": min(low, high), "high": max(low, high), "unit": "pct"}
        pct = _PCT_RE.search(text)
        if pct:
            fraction = float(pct.group(1)) / 100.0
            bound = _bound_around(text, pct.start(0), pct.end(0))
            return {
                "low": None if bound == "max" else fraction,
                "high": None if bound == "min" else fraction,
                "unit": "pct",
                "bound": bound,
                "directional": bool(bound) or _is_approximate(text, pct.start(0)),
            }
        bps = _BPS_RE.search(text)
        if bps:
            fraction = float(bps.group(1)) * 0.0001
            bound = _bound_around(text, bps.start(0), bps.end(0))
            return {
                "low": None if bound == "max" else fraction,
                "high": None if bound == "min" else fraction,
                "unit": "pct",
                "bound": bound,
                "directional": bool(bound) or _is_approximate(text, bps.start(0)),
            }
    if not pct_metric and (currency_metric or metric in _COUNT_METRICS or dollar_context):
        abs_range = _ABS_RANGE_RE.search(text)
        if abs_range:
            low_raw, unit_a, high_raw, unit_b = abs_range.groups()
            # Scale each endpoint by its OWN unit; inherit the other endpoint's unit only when one
            # is omitted ("between $900 million and $1 billion" -> 0.9 and 1.0, not 0.001 and 0.9).
            low_unit = (unit_a or unit_b or "b").lower()
            high_unit = (unit_b or unit_a or "b").lower()
            low_scale = 1.0 if low_unit in ("billion", "bn", "b") else 0.001
            high_scale = 1.0 if high_unit in ("billion", "bn", "b") else 0.001
            low, high = float(low_raw) * low_scale, float(high_raw) * high_scale
            return {**value, "low": min(low, high), "high": max(low, high), "unit": "bn"}
        if metric == "eps":
            usd_range = _PLAIN_USD_RANGE_RE.search(text)
            if usd_range:
                low, high = float(usd_range.group(1)), float(usd_range.group(2))
                return {**value, "low": min(low, high), "high": max(low, high), "unit": "usd"}
        abs_single = _ABS_RE.search(text)
        if abs_single:
            scale = 1.0 if abs_single.group(2).lower() in ("billion", "bn", "b") else 0.001  # -> billions
            number = float(abs_single.group(1)) * scale
            bound = _bound_around(text, abs_single.start(0), abs_single.end(0))
            return {
                "low": None if bound == "max" else number,
                "high": None if bound == "min" else number,
                "unit": "bn",
                "bound": bound,
                "directional": bool(bound) or _is_approximate(text, abs_single.start(0)),
            }
        if metric == "eps":
            usd_single = _PLAIN_USD_RE.search(text)
            if usd_single:
                number = float(usd_single.group(1))
                bound = _bound_around(text, usd_single.start(0), usd_single.end(0))
                return {
                    "low": None if bound == "max" else number,
                    "high": None if bound == "min" else number,
                    "unit": "usd",
                    "bound": bound,
                    "directional": bool(bound) or _is_approximate(text, usd_single.start(0)),
                }
    return value


def _parse_range(text: str, metric: str | None = None) -> tuple[float | None, float | None, str | None]:
    """Return ``(low, high, unit)`` for a growth/level (%) or absolute guidance phrase."""
    parsed = _parse_guidance_value(text, metric)
    return parsed["low"], parsed["high"], parsed["unit"]


def _pct_from(groups: tuple) -> tuple[float | None, float | None, str | None]:
    low_raw, _ua, high_raw, _ub = groups
    try:
        low, high = float(low_raw) / 100.0, float(high_raw) / 100.0
    except (TypeError, ValueError):
        return (None, None, None)
    return min(low, high), max(low, high), "pct"


_STRONG_RESULT_CUES = (
    "announced the following results",
    "today announced",
    "reported revenues",
    "reported net sales",
    "results for the",
)
_RESULT_CUES = (*_STRONG_RESULT_CUES, "compared to the corresponding period", "compared with the corresponding period")


def _is_result_statement(text: str) -> bool:
    low = text.lower()
    if any(cue in low for cue in _STRONG_RESULT_CUES):
        return True
    if _looks_like_guidance(text):
        return False
    if any(cue in low for cue in _RESULT_CUES):
        return True
    # Reported historical result: "Net sales and revenues decreased 2%, to $12.115 billion,
    # for the fourth quarter of 2026" must never be turned into future guidance merely because
    # it appears in an earnings release that also contains guidance.
    if re.search(
        r"\b(?:net\s+sales(?:\s+and\s+revenues)?|revenues?|net\s+income|earnings|sales)\b"
        r"[^.;]{0,100}\b(?:increased|decreased|rose|fell|declined|grew|improved|reduced|totaled|totalled|was|were)\b",
        low,
    ) and re.search(r"\b(?:for|in)\s+the\s+(?:first|second|third|fourth)\s+quarter\b|\b(?:full[- ]year|fiscal)\s+(?:20\d{2}|\d{4})\b|\b20\d{2}\s+results\b", low):
        return True
    return bool(
        re.search(r"\b(?:quarter|full[- ]year|fiscal\s+year)\s+(?:ended|results?)\b", low)
        and re.search(r"\b(?:was|were|totaled|totalled|compared\s+(?:with|to)|versus)\b", low)
    )


def _looks_like_guidance(text: str) -> bool:
    low = text.lower()
    return any(cue in low for cue in _FUTURE_CUES)


_METRIC_LABELS = (
    "revenue growth|sales growth|operating income growth|operating profit growth|"
    "annualized recurring revenue growth|arr growth|subscription revenue growth|remaining performance obligations growth|bookings growth|segment revenue growth|"
    "annualized recurring revenue|subscription revenue|current remaining performance obligations|remaining performance obligations|segment revenue|"
    "diluted share count|share count|tax rate|bookings|arr|rpo|"
    "revenue|net sales|total revenue|"
    "gross margin|operating margin|operating expenses|earnings per share|eps|free cash flow|fcf|operating cash flow|"
    "capital expenditures|capex|operating income|operating profit|net income|net earnings|net profit"
)
_METRIC_LABEL_RE = re.compile(rf"(?=\b(?:{_METRIC_LABELS})\b(?:\s+between|\s+of|\s+growth|\s*$|\s+in))", re.IGNORECASE)
_METRIC_WORD_RE = re.compile(rf"\b(?:{_METRIC_LABELS})\b", re.IGNORECASE)
# A basis qualifier may trail the figure after a comma; accept only bare qualifier clauses so a
# qualifier that introduces the next metric ("... revenue of $10bn, while revenue growth of 8% is on
# a constant-currency basis") is left to that metric's own figure.
_QUALIFIER_CONNECTORS = frozenset({"on", "in", "at", "excluding", "before", "after", "reported"})


def _split_guidance_blocks(chunks: list[str]) -> list[str]:
    """Split a one-line guidance block ('... quarter: revenue between X and Y gross margin between A and B ...')
    into per-figure fragments so each figure is parsed with the correct metric and period.

    The leading guidance opener is carried into every fragment: dropping it would also drop the
    forecasting/period cue ('Our FY2026 guidance: revenue ... and operating margin ...') and make
    the split figures unparseable.
    """
    out = []
    for chunk in chunks:
        if len(chunk) < 60 or (" between " not in chunk.lower() and ":" not in chunk):
            out.append(chunk)
            continue
        opener_match = re.match(r"^(.*?(?:guidance|outlook|targets?)[^:]{0,120}:)\s*", chunk, flags=re.IGNORECASE)
        opener = opener_match.group(1).strip() if opener_match else None
        block = chunk[opener_match.end() :] if opener_match else chunk
        parts = [p.strip() for p in _METRIC_LABEL_RE.split(block) if p.strip()]
        # Basis/segment qualifiers immediately before a metric label ("assume non-GAAP
        # operating margin", ", Creativity subscription revenue") belong to the following
        # fragment; the label-split strands them at the tail of the previous fragment.
        for idx in range(1, len(parts)):
            previous = parts[idx - 1]
            basis_match = re.search(r"\b(non[- ]GAAP|GAAP)\s*$", previous, re.IGNORECASE)
            if basis_match:
                parts[idx - 1] = previous[: basis_match.start()].rstrip(" ,;")
                parts[idx] = f"{basis_match.group(1)} {parts[idx]}"
                continue
            diluted_match = re.search(r"\b(diluted)\s*$", previous, re.IGNORECASE)
            if diluted_match:
                parts[idx - 1] = previous[: diluted_match.start()].rstrip(" ,;")
                parts[idx] = f"{diluted_match.group(1)} {parts[idx]}"
                continue
            segment_match = re.search(r"\s((?:[A-Z][\w&'\-]*)(?:\s+[A-Z][\w&'\-]*){0,2})$", previous)
            if segment_match and _clean_segment_label(segment_match.group(1)):
                parts[idx - 1] = previous[: segment_match.start()].rstrip(" ,;")
                parts[idx] = f"{segment_match.group(1)} {parts[idx]}"
        # Only split when it is genuinely a multi-figure block (>=2 distinct figure starts),
        # never a normal sentence that merely mentions a metric mid-way.
        # Keep only fragments that begin with a figure label; trailing narrative is dropped.
        figure_parts = [part for part in parts if _normalise_metric(part)]
        if len(figure_parts) >= 2:
            out.extend(f"{opener} {part}" if opener else part for part in figure_parts)
        else:
            out.append(chunk)
    return out


_FX_RE = re.compile(
    r"(?:f\s*/?\s*x|foreign\s+exchange|constant[- ]currency|constant[- ]dollar|currency)[ -]*(?:neutral|basis)"
    r"|constant[- ]currency|constant[- ]dollar"
    r"|excluding\s+(?:the\s+)?(?:(?:effects?|impact)\s+)?(?:of\s+)?(?:foreign\s+exchange|currency|f\s*/?\s*x)",
    re.IGNORECASE,
)
# Growth measured on a basis other than reported currency (organic/comparable/pro-forma/adjusted)
# cannot be safely reconciled against reported actuals; it is retained as a typed observation only.
_AMBIGUOUS_BASIS_RE = re.compile(r"\b(?:organic|underlying|pro[- ]forma|like[- ]for[- ]like|comparable|adjusted)\b", re.IGNORECASE)
_NON_GAAP_RE = re.compile(r"\bnon[- ]gaap\b", re.IGNORECASE)
_GAAP_RE = re.compile(r"\bgaap\b", re.IGNORECASE)
_BASIS_WORD_RE = re.compile(r"\bbasis\b", re.IGNORECASE)
_CHANGE_COMPARISON_RE = re.compile(r"\b(below|above|versus|vs\.?|compared\s+(?:with|to))\b", re.IGNORECASE)


def _qualifier_window(after: str) -> str:
    """Return the text after a figure that may carry this figure's own basis qualifier.

    A basis qualifier can follow the figure directly ("growth of 10% on a constant-currency basis")
    or trail it after a comma ("growth of 10%, on a constant-currency basis"). The comma case must
    not reach into a following metric's clause ("revenue of $10bn, while revenue growth of 8% is on
    a constant-currency basis"), so only a bare qualifier clause — introduced by a connector such as
    "on"/"in" and containing no metric label — is accepted past the first comma.
    """
    direct = re.split(r"[,;)]", after)[0]
    segments = re.split(r"[,;)]", after)
    if len(segments) < 2:
        return direct
    lead = re.match(r"\s*([A-Za-z]+)", segments[1])
    if not lead or lead.group(1).lower() not in _QUALIFIER_CONNECTORS:
        return direct
    metric = _METRIC_WORD_RE.search(segments[1])
    window = segments[1][: metric.start()] if metric else segments[1]
    return f"{direct} {window}"


def _accounting_basis(segment_before: str, after: str) -> str | None:
    """Accounting basis of THIS figure, not of the next figure in the same sentence.

    A prefix marker belongs to the figure ("GAAP operating margin of 20%"). The text after the
    figure can introduce the *next* figure's marker ("... and non-GAAP operating margin of 28%"),
    so a trailing marker only counts when it is an explicit basis qualifier attached to this
    figure ("on a non-GAAP basis", "(non-GAAP)").
    """
    if _NON_GAAP_RE.search(segment_before):
        return "non_gaap"
    if _GAAP_RE.search(segment_before):
        return "gaap"
    window = _qualifier_window(after)
    if _BASIS_WORD_RE.search(window):
        if _NON_GAAP_RE.search(window):
            return "non_gaap"
        if _GAAP_RE.search(window):
            return "gaap"
    direct = re.split(r"[,;)]", after)[0].lstrip()
    if direct.startswith("("):
        if _NON_GAAP_RE.search(direct):
            return "non_gaap"
        if _GAAP_RE.search(direct):
            return "gaap"
    return None


_SEGMENT_STOPWORDS = frozenset(
    {
        "we",
        "our",
        "the",
        "total",
        "full",
        "fiscal",
        "expect",
        "expects",
        "expected",
        "for",
        "in",
        "during",
        "guidance",
        "outlook",
        "target",
        "targets",
        "revenue",
        "subscription",
        "segment",
        "year",
        "and",
        "to",
        "be",
        "will",
        "is",
        "are",
    }
)


def _clean_segment_label(raw: str) -> str | None:
    words = []
    for word in re.findall(r"[A-Za-z&][A-Za-z0-9&'\-]*", raw or ""):
        if re.fullmatch(r"(?:20\d{2}|FY\d{2,4}|Q[1-4]\d{4})", word, re.IGNORECASE):
            continue
        if word.lower() in _SEGMENT_STOPWORDS:
            continue
        words.append(word)
    if not words:
        return None
    label = " ".join(words[-5:]).strip()
    return label or None


_CAP_SEGMENT_RE = r"((?:[A-Z][\w'\-]*)(?:\s+(?:&\s+)?[A-Z][\w'\-]*){0,4})"


def _segment_label(segment_before: str, metric: str | None) -> str | None:
    """Extract an explicit segment/customer-group label for segment-scoped metrics.

    Only labels attached to the metric phrase itself are used ("Cloud segment revenue",
    "Creativity subscription revenue"). Generic consolidated phrases ("total revenue")
    return ``None`` so existing consolidated commitments keep their identity.
    """
    if metric not in {"segment_revenue", "segment_revenue_growth", "subscription_revenue", "subscription_revenue_growth"}:
        return None
    text = segment_before or ""
    match = re.search(rf"{_CAP_SEGMENT_RE}\s+segment\s+(?:revenue|sales)\b", text)
    if match:
        return _clean_segment_label(match.group(1))
    if metric.startswith("subscription_revenue"):
        match = re.search(rf"{_CAP_SEGMENT_RE}\s+subscription\s+revenue\b", text)
        if match:
            return _clean_segment_label(match.group(1))
    # Lower-case single-word segment labels immediately before "segment revenue".
    match = re.search(r"\b([a-z][a-z0-9&'\-]*)\s+segment\s+revenues?\b", text)
    if match and match.group(1).lower() not in _SEGMENT_STOPWORDS:
        return match.group(1)
    return None


_IMMEDIATE_ACTUAL_BEFORE_RE = re.compile(
    r"(?:\b(?:delivered|reported|recorded|posted|totaled|totalled|generated|achieved)\b[^.;:]{0,90}"
    r"(?:revenue|sales|earnings|income|cash flow|arr|annualized recurring revenue|annualised recurring revenue|eps|bookings)"
    r"[^.;:]{0,25}(?:of|was|were|at|hit|reached)?\s*$"
    r"|\b(?:was|were)\s+$"
    r"|\b(?:increased|decreased|rose|fell|declined|grew|improved|reduced|expanded|contracted)\b[^.;:]{0,100}\b(?:to|by)\s+$"
    r"|\bexiting\s+the\s+(?:quarter|year|period)\s+was\s+$"
    r"|\b(?:exceeds?|triples?|totaled|totalled)\s+$)",
    re.IGNORECASE,
)
_IMMEDIATE_FORWARD_BEFORE_RE = re.compile(
    r"(?:\b(?:targets?|guidance|outlook|forecast)\b[^:]{0,60}:\s*[^.;:]{0,60}$"
    r"|\b(?:expect|expects|expected|plan|plans|project|projects|guidance|outlook|forecast)\b[^.;:]{0,60}(?:of|at|between|from|to|approximately|about)\s+$"
    r"|\b(?:expect|expects|expected|plan|plans|project|projects|guidance|outlook|forecast)\b[^.;:]{0,60}\bto\s+(?:exceed|reach|hit|be)\s+$)",
    re.IGNORECASE,
)


def _is_historical_actual_figure(sentence: str, match_start: int, match_end: int) -> bool:
    """True when a numeric figure is a reported/current actual rather than a forward target."""
    before = sentence[max(0, match_start - 180) : match_start]
    if not _IMMEDIATE_ACTUAL_BEFORE_RE.search(before):
        return False
    immediate = before[-100:]
    return not _IMMEDIATE_FORWARD_BEFORE_RE.search(immediate)


def _observations(sentence: str, metric_context: str | None, period: str, currency: str | None) -> list[dict]:
    """Classify each figure before allowing it to become a ledger target.

    Observations that are adjustments or FX-neutral are kept as typed commitments, but are
    never reconciled with reported actuals. Unclassified percentages are refused.
    """
    figures = list(_RANGE_RE.finditer(sentence))
    occupied = [(m.start(), m.end()) for m in figures]
    figures += [m for m in _PCT_RE.finditer(sentence) if not any(a <= m.start() < b for a, b in occupied)]
    figures += list(_BPS_RE.finditer(sentence))
    figures += list(_PP_RE.finditer(sentence))
    # Currency ranges must be parsed together, rather than as two amounts.
    amounts = list(_ABS_RANGE_RE.finditer(sentence))
    occupied = [(m.start(), m.end()) for m in amounts]
    amounts += [m for m in _ABS_RE.finditer(sentence) if not any(a <= m.start() < b for a, b in occupied)]
    if not amounts and metric_context == "eps":
        amounts = list(_PLAIN_USD_RANGE_RE.finditer(sentence)) or list(_PLAIN_USD_RE.finditer(sentence))
    elif re.search(r"earnings\s+per\s+share|\beps\b", sentence, re.IGNORECASE):
        # Table EPS ranges ("GAAP: $5.70 to $5.75") carry no bn/m unit and must not be
        # missed merely because the same sentence also contains $-billion amounts.
        occupied = [(m.start(), m.end()) for m in amounts]
        plain = list(_PLAIN_USD_RANGE_RE.finditer(sentence)) or list(_PLAIN_USD_RE.finditer(sentence))
        amounts += [m for m in plain if not any(a <= m.start() < b for a, b in occupied)]
    figures += amounts
    figures.sort(key=lambda m: m.start())
    result = []
    for i, match in enumerate(figures):
        left = figures[i - 1].end() if i else 0
        right = figures[i + 1].start() if i + 1 < len(figures) else len(sentence)
        before, after = sentence[left : match.start()], sentence[match.end() : right]
        # Commas/parentheses delimit independent changes, but a metric can be inherited from
        # the current sentence (or its immediately preceding sentence for "This is ...").
        segment_before = re.split(r"[,;(]", before)[-1]
        segment_after = re.split(r"[,;)]", after)[0]
        local = segment_before + match.group() + segment_after
        metric = _normalise_metric(segment_before) or _normalise_metric(segment_after) or metric_context
        if not metric:
            continue
        bps = match.re is _BPS_RE
        percent = match.re in (_PCT_RE, _RANGE_RE, _PP_RE)
        if not percent and not re.search(r"%|percent|bps|basis\s+points", match.group(), re.IGNORECASE) and _is_historical_actual_figure(sentence, match.start(), match.end()):
            continue
        comparison = _CHANGE_COMPARISON_RE.search(segment_after)
        prior = bool(comparison and re.search(r"\bprior\b.*(?:guidance|forecast|range|outlook)", segment_after, re.IGNORECASE))
        # An FX-basis qualifier may precede the figure ("constant currency revenue growth of 10%"),
        # head the sentence as its own comma clause ("In constant currency, we expect ..."), or
        # trail it after a comma ("revenue growth of 10%, on a constant-currency basis").
        basis_before = segment_before
        if i == 0:
            clauses = re.split(r"[,;(]", before)
            if len(clauses) > 1 and _FX_RE.search(clauses[0]):
                basis_before = f"{clauses[0]} {segment_before}"
        basis_text = basis_before + " " + _qualifier_window(after)
        fx = bool(_FX_RE.search(basis_text))
        ambiguous_basis = bool(_AMBIGUOUS_BASIS_RE.search(basis_text))
        growth = bool(re.search(r"\b(?:growth|grow|grows|growing)\b", segment_before, re.IGNORECASE))
        reference = None
        if bps:
            change_type = "bps_impact"
        elif percent and prior:
            change_type = "prior_guidance_revision"
            base = metric.removesuffix("_growth").replace("_", " ")
            reference = f"prior {period} {base} range" + (" midpoint" if re.search(r"mid[- ]?point", segment_after, re.IGNORECASE) else "")
        elif percent and comparison:
            if re.search(r"consensus", segment_after, re.IGNORECASE):
                change_type = "consensus_comparison"
            elif re.search(r"prior\s+(?:year|period|quarter)", segment_after, re.IGNORECASE):
                change_type = "prior_period_comparison"
            else:
                change_type = "relative_change"
            reference = segment_after.strip(" .")
        elif match.re is _PP_RE:
            change_type = "pp_change"
        elif re.search(r"contribut", local, re.IGNORECASE):
            # A $ contribution amount ("contribute $520 million to revenue") is not a
            # revenue level target and must not occupy the revenue commitment key.
            change_type = "growth_contribution" if percent else "contribution_amount"
        elif percent and fx and (growth or re.search(r"\bgrowth\b", sentence, re.IGNORECASE)):
            change_type = "growth_fx_neutral"
        elif percent and ambiguous_basis and (growth or re.search(r"\bgrowth\b", sentence, re.IGNORECASE)):
            # Organic/comparable/pro-forma growth is not reported-currency growth: keep it but do
            # not pretend it can be reconciled with a GAAP actual.
            change_type = "growth_basis_unstated"
        elif percent and growth:
            change_type = "growth_reported"
        elif not percent or (
            metric in {"operating_margin", "gross_margin", "tax_rate"}
            and re.search(r"\b(?:margin|rate)\b\s*(?:guidance\s*)?(?:of|between|:|is|at)\b", segment_before, re.IGNORECASE)
        ):
            change_type = "level"
        else:
            continue
        if change_type.startswith("growth_") and change_type != "growth_contribution":
            metric = metric if metric.endswith("_growth") else metric + "_growth"
            if metric.removesuffix("_growth") not in _GROWTH_BASES:
                continue
        elif metric.endswith("_growth") and change_type not in {"growth_reported", "growth_fx_neutral", "growth_basis_unstated", "growth_contribution"}:
            metric = metric.removesuffix("_growth")
        if bps or match.re is _PP_RE:
            number = float(match.group(1)) * (0.0001 if bps else 0.01)
            negative = re.search(r"\b(?:negative|declin\w*|headwind|reduction|reduc\w*|decreas\w*|lower)\b", local, re.IGNORECASE)
            positive = re.search(r"\b(?:positive|increas\w*|tailwind|expand\w*|improv\w*)\b", local, re.IGNORECASE)
            if number >= 0 and not negative and not positive and not match.group(1).startswith("+"):
                continue
            number = -abs(number) if negative else number
            parsed = {**_blank_value(), "low": number, "high": number, "unit": "pct", "directional": _is_approximate(sentence, match.start())}
        else:
            parsed = _parse_guidance_value(sentence[max(left, match.start() - 35) : match.end() + 20] if percent else local, "operating_margin" if percent else metric)
            if change_type in {"prior_guidance_revision", "relative_change", "consensus_comparison", "prior_period_comparison"} and comparison and comparison.group(1).lower() == "below":
                # "2% below the prior range" is a signed change of -2%. Either endpoint may be
                # absent for a one-sided phrase ("at least 2% below"), so negate each side
                # independently and flip the bound direction with the sign.
                negated_low = -abs(parsed["high"]) if parsed["high"] is not None else None
                negated_high = -abs(parsed["low"]) if parsed["low"] is not None else None
                parsed["low"], parsed["high"] = negated_low, negated_high
                if parsed["bound"] == "min":
                    parsed["bound"] = "max"
                elif parsed["bound"] == "max":
                    parsed["bound"] = "min"
        low, high, unit = parsed["low"], parsed["high"], parsed["unit"]
        if low is None and high is None:
            continue
        if unit == "bn":
            low = low * 1000 if low is not None else None
            high = high * 1000 if high is not None else None
            unit = "m"
        value = low if low is not None else high
        role = "one_sided_bound" if parsed["bound"] else "range" if low != high else "management_target" if re.search(r"\btarget", sentence, re.IGNORECASE) else "management_expectation"
        if re.search(r"\b(?:scenario|assuming|assume|hypothetical)\b", segment_before, re.IGNORECASE):
            role = "scenario_assumption"
        if change_type == "growth_fx_neutral" or (change_type == "level" and fx):
            basis_value = "fx_neutral"
        elif change_type == "growth_basis_unstated":
            basis_value = "unstated"
        elif change_type == "growth_reported":
            basis_value = "yoy"
        else:
            basis_value = "reported"
        segment = _segment_label(segment_before, metric)
        result.append(
            {
                **parsed,
                "low": low,
                "high": high,
                "unit": unit,
                "metric": metric,
                "segment": segment,
                "period": period,
                "currency": None if metric.removesuffix("_growth") in _COUNT_METRICS else (currency or ("USD" if "$" in match.group() else None)),
                "change_type": change_type,
                "sign": "negative" if value < 0 else "positive" if value > 0 else "zero",
                "comparison_reference": reference,
                "reference_metric": metric.removesuffix("_growth"),
                "role": role,
                "basis": basis_value,
                "accounting_basis": _accounting_basis(segment_before, after),
                "source_excerpt": sentence.strip(),
            }
        )
    return result


def extract_commitments(disclosures: list[dict], *, metrics_series: dict | None = None, as_of: str, currency: str | None = None) -> list[dict]:
    """Extract point-in-time quantitative commitments from disclosure records.

    ``disclosures`` items: ``{"text", "published", "source_url", "evidence_id",
    "locator", "kind"}``. Returns ledger input dicts (see :mod:`ledger`) with ``published``
    strictly <= ``as_of`` and reconciled ``actual`` from ``metrics_series`` where comparable.
    """
    metrics_series = metrics_series or {}
    commitments: dict[tuple[str, str, str, str, str, str], dict] = {}
    for record in disclosures or []:
        published = str(record.get("published") or "")[:10]
        if not published or published > as_of:
            continue
        text = str(record.get("text") or "")
        sentence_chunks = [chunk.strip() for chunk in re.split(r"(?<=;)\s+|(?<=[.!?])\s+(?=[\"\'\u2018\u201c\u201dA-Z0-9\u2022\-])|\n|\s{2,}", text) if chunk and chunk.strip()]
        setting_period = _guidance_setting_period(sentence_chunks[0]) if sentence_chunks else None
        low_text = text.lower()
        guidance_present = bool(re.search(r"(providing|reiterat\w*|raising|lowering|maintain\w*)\s+(?:the\s+)?(?:following\s+)?guidance|guidance\s+for\s+its|outlook\s+for", low_text))
        sentence_iter = _split_guidance_blocks(sentence_chunks)
        block_period = setting_period
        years = set(re.findall(r"\b20\d{2}\b", text))
        shared_period = _period_from_text(text) if len(years) == 1 else None
        context_metric = None
        context_period = None
        context_guidance = False
        for sentence in sentence_iter:
            sentence = _normalise_decimal_commas(sentence)
            # A new "guidance for ... quarter/year" opener updates the period for following figures.
            opener = _guidance_setting_period(sentence)
            if opener:
                block_period = opener
            metric = _normalise_metric(sentence)
            if _is_result_statement(sentence):
                context_guidance = False
                continue
            inherited = bool(re.match(r"\s*(?:this|that|it)\b", sentence, re.IGNORECASE))
            if not (_looks_like_guidance(sentence) or (guidance_present and _period_from_text(sentence) is not None) or (inherited and context_guidance)):
                continue
            period = _period_from_text(sentence) or block_period or (context_period if inherited else None) or shared_period
            if period is None:
                continue
            metric = metric or (context_metric if inherited else None)
            if metric is None:
                continue
            context_metric, context_period, context_guidance = metric, period, True
            observations = _observations(sentence, metric, period, currency)
            if not observations:
                # A qualitative abandonment/shock has no figure and usually no stated basis, so it
                # applies to every commitment of this metric/period/change type regardless of basis.
                # A segment-scoped qualitative statement only applies to that segment's commitments.
                target_type = "growth_reported" if metric.endswith("_growth") else "level"
                qualitative_segment = _segment_label(sentence, metric)
                for key, existing in commitments.items():
                    if key[:3] != (metric, period, target_type):
                        continue
                    if qualitative_segment and len(key) > 5 and key[5] and key[5] != qualitative_segment:
                        continue
                    _apply_qualitative_update(existing, sentence, published)
                continue
            for parsed in observations:
                _record_observation(commitments, parsed, sentence, record, published)

    result = []
    cutoff = str(as_of)[:10]
    for commitment in commitments.values():
        commitment.pop("_source_published", None)
        commitment.pop("_original_published", None)
        if commitment["change_type"] in {"level", "growth_reported"}:
            _reconcile_actual(commitment, metrics_series, cutoff=cutoff)
        result.append(commitment)
    result.sort(key=lambda c: (c["period"], c["metric"], c["change_type"], str(c.get("accounting_basis") or ""), str(c.get("basis") or ""), str(c.get("segment") or "")))
    return result


def _commitment_key(parsed: dict) -> tuple[str, str, str, str, str, str]:
    """Identity of a commitment: metric/period/change type plus normalised bases and segment.

    The accounting basis, the FX basis and any explicit segment are part of the identity, so
    GAAP and non-GAAP guidance (or reported-currency and constant-currency targets, or two
    segments' subscription revenue) for the same metric/period coexist as separate commitments
    instead of one absorbing the other as a "revision". An unstated accounting basis is grouped
    with reported, matching :func:`ledger.accounting_basis_compatible` (which reconciles unstated
    guidance against reported actuals), so an explicit GAAP restatement still merges into the
    original commitment.
    """
    return (
        parsed["metric"],
        parsed["period"],
        parsed["change_type"],
        normalise_accounting_basis(parsed["accounting_basis"]) or "reported",
        "fx_neutral" if parsed["basis"] == "fx_neutral" else "reported",
        str(parsed.get("segment") or ""),
    )


def _commitment_id(parsed: dict) -> str:
    parts = [parsed["metric"], parsed["period"]]
    if parsed["change_type"] not in {"level", "growth_reported"}:
        parts.append(parsed["change_type"])
    accounting_basis = normalise_accounting_basis(parsed["accounting_basis"])
    if accounting_basis is not None:
        parts.append(accounting_basis)
    if parsed["basis"] == "fx_neutral" and parsed["change_type"] == "level":
        parts.append("fx_neutral")
    segment = str(parsed.get("segment") or "").strip()
    if segment:
        parts.append(re.sub(r"[^a-z0-9]+", "_", segment.lower()).strip("_"))
    return ":".join(parts)


def _record_observation(commitments: dict, parsed: dict, sentence: str, record: dict, published: str) -> None:
    metric, period = parsed["metric"], parsed["period"]
    change_type = parsed["change_type"]
    key = _commitment_key(parsed)
    low, high, unit = parsed["low"], parsed["high"], parsed["unit"]
    if key not in commitments:
        commitments[key] = {
            "commitment_id": _commitment_id(parsed),
            "metric": metric,
            "segment": parsed.get("segment"),
            "period": period,
            "basis": parsed["basis"],
            "accounting_basis": parsed["accounting_basis"],
            "currency": parsed["currency"],
            "change_type": change_type,
            "sign": parsed["sign"],
            "comparison_reference": parsed["comparison_reference"],
            "reference_metric": parsed["reference_metric"],
            "role": parsed["role"],
            "source_excerpt": parsed["source_excerpt"],
            "representative": "management",
            "published": published,
            "original": {
                "low": low,
                "high": high,
                "definition": metric,
                "unit": unit,
                "deadline": None,
                "bound": parsed["bound"],
                "directional": bool(parsed["directional"]),
                "change_type": change_type,
                "sign": parsed["sign"],
                "comparison_reference": parsed["comparison_reference"],
                "reference_metric": parsed["reference_metric"],
                "role": parsed["role"],
            },
            "bound": parsed["bound"],
            "directional": bool(parsed["directional"]),
            "revisions": [],
            "actual": None,
            "actual_period": period,
            "actual_definition": metric,
            "external_shock": any(cue in sentence.lower() for cue in _SHOCK_CUES),
            "explanation": None,
            "definition_changed": any(cue in sentence.lower() for cue in _DEFINITION_CUES),
            "abandoned": False,
            "deadline_met": None,
            "evidence": [
                {
                    "evidence_id": record.get("evidence_id"),
                    "source_url": record.get("source_url"),
                    "company_id": record.get("company_id"),
                    "quote": sentence.strip()[:280],
                    "published_at": published,
                }
            ],
            "_source_published": published,
            "_original_published": published,
        }
    else:
        commitment = commitments[key]
        if published < commitment["_source_published"]:
            return
        explicit_target = bool(re.search(r"\b(?:targets?|guidance|outlook)\b[^:]{0,80}:", sentence, re.IGNORECASE))
        existing_explicit = bool(re.search(r"\b(?:targets?|guidance|outlook)\b[^:]{0,80}:", str(commitment.get("source_excerpt") or ""), re.IGNORECASE))
        same_original_publication = published == commitment.get("_original_published")
        if same_original_publication and explicit_target and not existing_explicit and (low, high) != (commitment["original"].get("low"), commitment["original"].get("high")):
            commitment["original"].update({
                "low": low,
                "high": high,
                "unit": unit,
                "bound": parsed["bound"],
                "directional": bool(parsed["directional"]),
                "role": parsed["role"],
                "change_type": change_type,
            })
            commitment.update({
                "currency": parsed["currency"],
                "sign": parsed["sign"],
                "role": parsed["role"],
                "source_excerpt": parsed["source_excerpt"],
                "accounting_basis": parsed["accounting_basis"],
                "basis": parsed["basis"],
                "evidence": [
                    {
                        "evidence_id": record.get("evidence_id"),
                        "source_url": record.get("source_url"),
                        "company_id": record.get("company_id"),
                        "quote": sentence.strip()[:280],
                        "published_at": published,
                    }
                ],
                "_source_published": published,
            })
            return
        revision = {"date": published, "low": low, "high": high, "bound": parsed["bound"], "directional": bool(parsed["directional"])}
        if unit != commitment["original"].get("unit"):
            revision["definition"] = metric + "_unit_changed"
        if any(cue in sentence.lower() for cue in _DEFINITION_CUES):
            commitment["definition_changed"] = True
            revision["kind"] = "definition_change"
            revision.setdefault("definition", metric + "_definition_changed")
        if any(cue in sentence.lower() for cue in _REVISION_CUES):
            revision.setdefault("kind", "revision")
        if any(cue in sentence.lower() for cue in _ABANDON_CUES):
            commitment["abandoned"] = True
        if any(cue in sentence.lower() for cue in _SHOCK_CUES):
            commitment["external_shock"] = True
        # A repeated reference to the same range counts once: a revision is recorded only
        # when the range/bound/definition actually changed (definition changes are recorded
        # even at the same numeric range so comparability breaks stay visible).
        already_recorded = any(
            item.get("low") == revision["low"] and item.get("high") == revision["high"] and item.get("bound") == revision["bound"] and item.get("definition") == revision.get("definition")
            for item in commitment["revisions"]
        )
        if (
            not already_recorded
            and (
                revision["low"] != commitment["original"]["low"]
                or revision["high"] != commitment["original"]["high"]
                or revision.get("kind") == "definition_change"
                or revision.get("definition")
            )
        ):
            commitment["revisions"].append(revision)
        commitment["_source_published"] = published


def _apply_qualitative_update(commitment: dict | None, sentence: str, published: str) -> None:
    if commitment is None or published < commitment["_source_published"]:
        return
    low = sentence.lower()
    if any(cue in low for cue in _ABANDON_CUES):
        commitment["abandoned"] = True
    if any(cue in low for cue in _SHOCK_CUES):
        commitment["external_shock"] = True
    if any(cue in low for cue in _DEFINITION_CUES):
        commitment["definition_changed"] = True
        commitment.setdefault("revisions", []).append(
            {
                "date": published,
                "low": commitment["original"].get("low"),
                "high": commitment["original"].get("high"),
                "kind": "definition_change",
                "definition": str(commitment.get("metric") or "") + "_definition_changed",
            }
        )
    commitment["_source_published"] = published


def _reconcile_actual(commitment: dict, metrics_series: dict, *, cutoff: str) -> None:
    """Fill the realised actual for the commitment's forecast period from the metric history.

    Hindsight control: an actual is only used when the metric feed was observable by ``cutoff``.
    The annual history rows carry only ``metrics`` (no filing date), so the period-end date is
    used as the observable date; if it is after the cutoff the actual is unknown at that point.

    Basis control: reported actuals are GAAP/consolidated facts, so non-GAAP guidance and
    FX-neutral guidance are never reconciled against them; the commitment is retained and
    marked incomparable instead.
    """
    if commitment.get("basis") == "fx_neutral":
        commitment["incomparable_reason"] = "fx_basis_mismatch: FX-neutral guidance is not reconciled to reported actuals"
        return
    basis_ok, basis_reason = accounting_basis_compatible(commitment.get("accounting_basis"), "reported")
    if not basis_ok:
        commitment["actual_accounting_basis"] = "reported"
        commitment["incomparable_reason"] = basis_reason
        return
    period = commitment["period"]
    metric = commitment["metric"]
    fy_end_month = None
    annual_dates = []
    for rows in metrics_series.values():
        for row in rows or []:
            if not isinstance(row, (list, tuple)) or len(row) < 2 or row[1] is None:
                continue
            if len(row) >= 3 and str(row[2]) == "quarter":
                continue
            try:
                annual_dates.append(int(str(row[0])[5:7]))
            except (TypeError, ValueError):
                continue
    if annual_dates:
        fy_end_month = max(set(annual_dates), key=annual_dates.count)
    if _period_after_cutoff(period, cutoff, fiscal_year_end_month=fy_end_month):
        return
    series = metrics_series.get(metric) or []
    actual = _series_value_for_period(series, period)
    if actual is None:
        # derive growth/level from base metrics for FY/quarter periods if a direct series is absent.
        actual = _derive_actual(metric, period, metrics_series)
    if actual is None:
        return
    commitment["actual"] = actual
    commitment["actual_period"] = period
    commitment["actual_definition"] = metric
    commitment["actual_accounting_basis"] = "reported"
    if commitment.get("original", {}).get("unit") == "pct":
        # guidance recorded as fraction; keep consistent.
        commitment["actual"] = float(actual)


# An annual/quarterly result is not observable until the report is filed; without a per-point
# filing date we apply a conservative reporting lag so an actual is never used on the period-end
# date itself (which would be hindsight).
_REPORTING_LAG_DAYS = 45


def _period_after_cutoff(period: str, cutoff: str, fiscal_year_end_month: int | None = None) -> bool:
    """True when the outcome of ``period`` was not yet observable by ``cutoff`` (+ reporting lag)."""
    if not cutoff:
        return False
    import calendar as _calendar  # pylint: disable=import-outside-toplevel
    import datetime as _dt  # pylint: disable=import-outside-toplevel

    try:
        cutoff_date = _dt.date.fromisoformat(str(cutoff)[:10])
    except ValueError:
        return False
    fy_month = fiscal_year_end_month or 12
    period_end = None
    if period.startswith("FY"):
        year = int(period[2:])
        last_day = _calendar.monthrange(year, fy_month)[1]
        period_end = _dt.date(year, fy_month, last_day)
    else:
        match = re.match(r"Q([1-4])(\d{4})", period)
        if match:
            quarter = int(match.group(1))
            fy_year = int(match.group(2))
            # Quarter ends step back from the fiscal year-end month; early fiscal quarters can
            # fall in the prior calendar year (e.g. a September year-end's Q1 is December prior).
            target_month = (fy_month - 1 - 3 * (4 - quarter)) % 12 + 1
            target_year = fy_year if target_month <= fy_month else fy_year - 1
            last_day = _calendar.monthrange(target_year, target_month)[1]
            period_end = _dt.date(target_year, target_month, last_day)
    if period_end is None:
        return False
    observable = period_end + _dt.timedelta(days=_REPORTING_LAG_DAYS)
    return observable > cutoff_date


def _month_shift(_date, months: int):
    import calendar as _calendar  # pylint: disable=import-outside-toplevel

    year = _date.year + (_date.month - 1 + months) // 12
    month = (_date.month - 1 + months) % 12 + 1
    day = min(_date.day, _calendar.monthrange(year, month)[1])
    return _date.replace(year=year, month=month, day=day)


def _derive_quarter_actual(metric, period, metrics_series):
    import datetime as _dt  # pylint: disable=import-outside-toplevel

    match = re.match(r"Q([1-4])(\d{4})", period)
    if not match:
        return None
    quarter = int(match.group(1))
    year = int(match.group(2))
    series = metrics_series.get(metric) or []

    def _is_quarter_row(row):
        return len(row) >= 3 and str(row[2]) in {"quarter", "quarter_derived"}

    def _annual_ends(rows):
        ends = []
        for row in rows:
            if not isinstance(row, (list, tuple)) or len(row) < 2 or row[1] is None:
                continue
            if len(row) >= 3 and str(row[2]) == "quarter":
                continue
            text = str(row[0])[:10]
            try:
                ends.append(_dt.date.fromisoformat(text))
            except ValueError:
                continue
        return ends

    # Infer the issuer's fiscal year-end from available annual points (latest series first).
    fy_end = None
    all_annual = []
    for rows in metrics_series.values():
        all_annual.extend(_annual_ends(rows or []))
    same_year = [d for d in all_annual if d.year == year]
    if same_year:
        fy_end = max(same_year)
    elif all_annual:
        latest = max(all_annual)
        try:
            fy_end = latest.replace(year=year)
        except ValueError:
            fy_end = latest.replace(year=year, day=28)

    candidate_points = []
    for row in series:
        if not isinstance(row, (list, tuple)) or len(row) < 2 or row[1] is None or not _is_quarter_row(row):
            continue
        try:
            d = _dt.date.fromisoformat(str(row[0])[:10])
        except ValueError:
            continue
        candidate_points.append((d, float(row[1])))

    if fy_end is not None and candidate_points:
        # Fiscal Q4 ends on the annual fiscal year-end; Q3/Q2/Q1 step back three months each.
        target = _month_shift(fy_end, -3 * (4 - quarter))
        scored = sorted(((abs((d - target).days), value) for d, value in candidate_points), key=lambda item: item[0])
        if scored and scored[0][0] <= 35:
            return scored[0][1]

    # Fallback: calendar-quarter proximity matching for issuers with a December year-end.
    month_end = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}[quarter]
    candidates = []
    for d, value in candidate_points:
        if d.year == year:
            candidates.append((abs((d.month - month_end[0]) * 30 + (d.day - month_end[1])), value))
    if candidates:
        candidates.sort()
        if candidates[0][0] <= 60:
            return candidates[0][1]
    return None


def _series_value_for_period(series: list, period: str):
    """Return the actual only for a like-for-like period (annual vs quarter), never mixed."""
    want_quarter = bool(re.match(r"Q[1-4]\d{4}", period))
    year = period[2:] if period.startswith("FY") else (period[1:5] if want_quarter else None)
    candidates = []
    for row in series:
        if not isinstance(row, (list, tuple)) or len(row) < 2:
            continue
        period_end = str(row[0])
        value = row[1]
        basis = row[2] if len(row) >= 3 else "annual"
        if value is None:
            continue
        if want_quarter:
            if basis != "quarter":
                continue
            if not _period_matches(period_end, period):
                continue
            candidates.append(float(value))
        else:
            # annual: only an annual observation whose year matches; never a quarter point.
            if basis != "annual":
                continue
            if period.startswith("FY") and period_end[:4] == year:
                candidates.append(float(value))
    return candidates[-1] if candidates else None


_SETTING_RE = re.compile(
    r"(?:guidance|outlook)\s+(?:for|is)?\s*(?:its|the)?\s*(?:(fiscal)\s+)?(first|second|third|fourth|20\d{2})\s*(?:quarter|fiscal\s+quarter)?",
    re.IGNORECASE,
)


def _guidance_setting_period(text: str) -> str | None:
    """Extract 'guidance for its fiscal 2016 second quarter' -> 'Q22016' or 'FY2024'."""
    lower = text.lower()
    # e.g. "guidance for its fiscal 2016 second quarter"
    flat = re.sub(r"\s+", " ", lower)
    q = re.search(r"guidance\s+for\s+(?:the\s+)?(?:its\s+)?(?:fiscal\s+)?(20\d{2})\s+(first|second|third|fourth)\s+quarter", flat)
    if q:
        return f"Q{_ORDINAL[q.group(2)]}{q.group(1)}"
    q2 = re.search(r"guidance\s+for\s+(?:the\s+)?(first|second|third|fourth)\s+quarter\s+of\s+(?:fiscal\s+|fy\s*)?(20\d{2})", flat)
    if q2:
        return f"Q{_ORDINAL[q2.group(1)]}{q2.group(2)}"
    fy = re.search(r"(?:full[- ]year|fiscal[- ]year|fiscal)\s+(20\d{2})[^.]{0,40}(?:guidance|outlook|expect)", lower)
    if fy:
        return f"FY{fy.group(1)}"
    fy2 = re.search(r"(?:guidance|outlook)\s+for\s+(?:the\s+)?(?:full[- ]year|fiscal[- ]year|fiscal)\s+(20\d{2})", lower)
    if fy2:
        return f"FY{fy2.group(1)}"
    # Earnings-release target tables: "first quarter FY2027 targets:" / "FY2027 targets:".
    q3 = re.search(r"(first|second|third|fourth)\s+quarter\s+(?:of\s+)?(?:fiscal\s+|fy\s*)?(20\d{2})\s+targets?\b", flat)
    if q3:
        return f"Q{_ORDINAL[q3.group(1)]}{q3.group(2)}"
    fy3 = re.search(r"\bfy\s?(20\d{2})\s+targets?\b", flat) or re.search(r"\b(20\d{2})\s+targets?\b", flat)
    if fy3:
        return f"FY{fy3.group(1)}"
    return None


def _period_matches(period_end: str, period: str) -> bool:
    year = str(period_end)[:4]
    if period.startswith("FY"):
        return period[2:] == year
    match = re.match(r"Q([1-4])(\d{4})", period)
    if match:
        month = str(period_end)[5:7]
        quarter = (int(month) - 1) // 3 + 1 if month.isdigit() else None
        return str(period_end)[:4] == match.group(2) and quarter == int(match.group(1))
    return False


def _derive_actual(metric: str, period: str, metrics_series: dict):
    """Derive growth/level metrics for FY/quarter periods from the canonical series."""
    if re.match(r"Q[1-4]\d{4}", period):
        return _derive_quarter_actual(metric, period, metrics_series)

    def _year_value(name, target_year):
        for row in metrics_series.get(name) or []:
            if str(row[0])[:4] == target_year and row[1] is not None:
                return float(row[1])
        return None

    if not period.startswith("FY"):
        return None
    year = period[2:]
    prev = str(int(year) - 1)
    if metric == "revenue_growth":
        cur, prv = _year_value("revenue", year), _year_value("revenue", prev)
        return (cur / prv - 1.0) if (cur and prv) else None
    if metric == "operating_income_growth":
        cur, prv = _year_value("operating_income", year), _year_value("operating_income", prev)
        return (cur / prv - 1.0) if (cur and prv) else None
    if metric in ("operating_margin", "gross_margin"):
        revenue = _year_value("revenue", year)
        if not revenue:
            return None
        if metric == "operating_margin":
            value = _year_value("operating_income", year)
        else:
            value = _year_value("gross_profit", year) if _year_value("gross_profit", year) is not None else None
            if value is None:
                cogs = _year_value("cogs", year)
                value = (revenue - cogs) if cogs is not None else None
        return (value / revenue) if value is not None else None
    if metric in ("capex", "revenue", "fcf", "operating_cash_flow", "operating_income"):
        if metric == "fcf":
            ocf = _year_value("operating_cash_flow", year)
            capex = _year_value("capex", year)
            return (ocf - capex) if ocf is not None and capex is not None else None
        return _year_value(metric, year)
    # Generic growth for the broadened absolute/count metrics (ARR, subscription
    # revenue, RPO, bookings, segment revenue, share counts, ...).
    if metric.endswith("_growth"):
        base = metric.removesuffix("_growth")
        cur = _year_value(base, year)
        prv = _year_value(base, prev)
        if cur is not None and prv:
            return cur / prv - 1.0
        if base == "diluted_share_count":
            cur, prv = _year_value("diluted_shares", year), _year_value("diluted_shares", prev)
            return (cur / prv - 1.0) if (cur is not None and prv) else None
        if base == "share_count":
            cur, prv = _year_value("shares_outstanding", year), _year_value("shares_outstanding", prev)
            return (cur / prv - 1.0) if (cur is not None and prv) else None
        return None
    if metric in ("arr", "subscription_revenue", "remaining_performance_obligations", "current_remaining_performance_obligations", "bookings", "segment_revenue", "eps"):
        return _year_value(metric, year)
    if metric == "diluted_share_count":
        return _year_value(metric, year) if _year_value(metric, year) is not None else _year_value("diluted_shares", year)
    if metric == "share_count":
        value = _year_value(metric, year)
        if value is None:
            value = _year_value("shares_outstanding", year)
        return value if value is not None else _year_value("diluted_shares", year)
    if metric == "tax_rate":
        value = _year_value("tax_rate", year)
        if value is None:
            value = _year_value("effective_tax_rate", year)
        if value is None:
            value = _year_value("cash_tax_rate", year)
        return value
    return None


def disclosures_from_records(records: list[dict]) -> list[dict]:
    """Adapt generic evidence records (``url``/``text``/``published_at``...) to disclosures."""
    out = []
    for record in records or []:
        text = record.get("text") or record.get("quote") or ""
        if not text:
            continue
        metadata = record.get("metadata") if isinstance(record.get("metadata"), dict) else {}
        published = record.get("published_at") or record.get("filed") or record.get("available_at")
        if not published:
            published = metadata.get("published") or metadata.get("filed")
        out.append(
            {
                "text": text,
                "published": str(published)[:10] if published else None,
                "source_url": record.get("url") or record.get("source_url"),
                "evidence_id": record.get("evidence_id"),
                "locator": record.get("locator"),
                "kind": record.get("kind"),
                # Ownership metadata is preserved so the ledger boundary and downstream consumers
                # can prove the disclosure is subject-owned.
                "company_id": record.get("company_id") or metadata.get("company_id"),
            }
        )
    return out


def _resolve_subject_id(analysis: dict, explicit: str | None) -> str | None:
    """Resolve the analyzed issuer's subject id from an explicit override or the analysis identity."""
    if explicit:
        value = str(explicit).strip().lower()
        return value or None
    package = analysis.get("financial_package") if isinstance(analysis.get("financial_package"), dict) else {}
    inputs = package.get("company_inputs") if isinstance(package.get("company_inputs"), dict) else {}
    identity = analysis.get("identity") if isinstance(analysis.get("identity"), dict) else {}
    for candidate in (inputs.get("company_id"), identity.get("company_id"), identity.get("ticker"), analysis.get("ticker")):
        value = str(candidate).strip().lower() if candidate else ""
        if value and value != "unknown":
            return value
    return None


def build_ledger_inputs(analysis: dict, *, as_of: str, disclosures: list[dict] | None = None, subject_id: str | None = None) -> dict:
    """Build ``{"commitments", "sources", "limitations"}`` for a payload's ``guidance`` block.

    ``analysis`` is a unified ``analyze_ticker`` result (or the normalized payload). Disclosures
    default to filing/press excerpts found in ``analysis["evidence"]``; a caller may pass extra
    ``disclosures``. Point-in-time: only records published on/before ``as_of`` are used.

    Ownership is enforced at this shared boundary: only subject-owned records may produce
    subject commitments. Evidence is filtered through
    :func:`invest.analysis.evidence_scope.subject_evidence`, and explicit disclosures are
    classified and dropped when they are not attributable to the subject. When the subject
    identity cannot be established the ledger is refused (with a limitation) rather than
    silently accepting every record.
    """
    evidence = analysis.get("evidence") or []
    subject = _resolve_subject_id(analysis, subject_id)
    cutoff = str(as_of)
    if subject is None:
        return {
            "commitments": [],
            "sources": [],
            "limitations": ["guidance ledger not built: the subject issuer identity could not be established, so no disclosure can be attributed to the subject"],
            "as_of": cutoff,
            "subject_id": None,
        }
    limitations = []
    if disclosures is None:
        evidence_records = [record for record in evidence if isinstance(record, dict)]
        owned = subject_evidence(evidence_records, subject_id=subject)
        dropped = len(evidence_records) - len(owned)
        records = disclosures_from_records(owned)
    else:
        records = []
        dropped = 0
        for record in disclosures or []:
            if isinstance(record, dict) and classify_evidence_scope(record, subject_id=subject).ownership == SUBJECT:
                records.append(record)
            else:
                dropped += 1
    if dropped:
        limitations.append(f"{dropped} evidence/disclosure record(s) excluded because ownership is not attributable to subject {subject}")
    metrics_series, currency = _metrics_series_from_analysis(analysis)
    commitments = extract_commitments(records, metrics_series=metrics_series, as_of=str(as_of)[:10], currency=currency)
    sources = sorted({(c.get("evidence") or [{}])[0].get("source_url") for c in commitments if (c.get("evidence") or [{}])[0].get("source_url")})
    if not commitments:
        limitations.append("no explicit quantitative guidance parsed from available disclosures")
    return {"commitments": commitments, "sources": sources, "limitations": limitations, "as_of": str(as_of), "subject_id": subject}


def _metrics_series_from_analysis(analysis: dict) -> tuple[dict, str | None]:
    """Extract canonical metric series from an analysis/payload, mapping history + actuals."""
    payload = analysis.get("financial_package", {}).get("company_inputs") if isinstance(analysis.get("financial_package"), dict) else None
    if payload is None:
        payload = analysis
    series: dict[str, list] = {}
    history = payload.get("history") or []
    rows = history if isinstance(history, list) else []
    for row in rows:
        if not isinstance(row, dict):
            continue
        period_end = row.get("period_end")
        metrics = row.get("metrics") or {}
        for key, value in metrics.items():
            if value is None:
                continue
            series.setdefault(key, []).append((period_end, value))
    currency = payload.get("reporting_currency") or payload.get("currency")
    return series, currency


__all__ = [
    "GUIDANCE_CUES",
    "acquire_guidance_disclosures",
    "acquire_guidance_evidence",
    "acquire_quarterly_series",
    "build_ledger_from_cik",
    "build_ledger_inputs",
    "disclosures_from_records",
    "enrich_metrics_series_with_quarters",
    "extract_commitments",
    "extract_earnings_guidance",
]


# --- earnings-release (8-K Item 2.02 / 6-K exhibit) acquisition --------------------------

_EARNINGS_CUES = ("expect", "outlook", "guidance", "anticipate", "target", "full-year", "full year", "we project", "we believe")


def _html_to_text(html: str) -> str:
    """Strip tags/scripts/styles and normalise whitespace from a filing document (untrusted).

    Block boundaries (paragraphs, table rows, line breaks, list items) become newlines so
    guidance tables keep their row structure instead of collapsing into one giant sentence.
    HTML entities are decoded (``&#126;`` -> ``~``, ``&#8220;`` -> a quote) after tag removal
    so an approximate qualifier in a target footnote is not silently dropped.
    """
    import html as _stdlib_html  # pylint: disable=import-outside-toplevel
    import re as _re  # pylint: disable=import-outside-toplevel

    text = _re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", html or "")
    text = _re.sub(r"(?i)<br[^>]*>", "\n", text)
    text = _re.sub(r"(?i)</(?:p|tr|li|div|h[1-6])\s*>", "\n", text)
    text = _re.sub(r"(?i)<(?:p|tr|li|div)[^>]*>", "\n", text)
    text = _re.sub(r"(?i)</t[dh]\s*>", " ", text)
    text = _re.sub(r"(?s)<[^>]+>", " ", text)
    text = _stdlib_html.unescape(text)
    text = _re.sub(r"[ \t\r\f\v]+", " ", text)
    text = _re.sub(r" *\n *", "\n", text)
    text = _re.sub(r"\n{3,}", "\n\n", text)
    return text


def _has_guidance_number(text: str) -> bool:
    return bool(
        _RANGE_RE.search(text)
        or _PCT_RE.search(text)
        or _BPS_RE.search(text)
        or _ABS_RE.search(text)
        or _PLAIN_USD_RANGE_RE.search(text)
        or _PLAIN_USD_RE.search(text)
    )


def extract_earnings_guidance(
    text: str,
    *,
    published: str,
    source_url: str | None = None,
    evidence_id: str | None = None,
    max_length: int = 200_000,
    company_id: str | None = None,
    available_at: str | None = None,
) -> list[dict]:
    """Extract disclosure records from an earnings-release document for :func:`extract_commitments`.

    Fragments carrying a forward-looking cue, a guidance metric and either a numeric phrase or a
    qualitative withdrawal/revision/definition-change statement are kept. Table rows under a
    "targets/guidance for FYxxxx" heading inherit that heading as context (period + cue), so a
    row such as ``Total revenue $27.90 billion to $28.10 billion`` is not lost merely because
    the row itself contains no year. Historical result statements are not kept on the heading's
    behalf alone: a fragment still needs a metric and a number (or a qualitative update cue).
    Returns ``[{text, published, source_url, evidence_id, kind, ...}]``.
    """
    body = _html_to_text(text)[:max_length]
    raw_fragments = re.split(r"(?<=[.;])\s+(?=[A-Z(“])|\n+|\s*•\s*", body)
    # Table label/value cells can land in adjacent fragments ("Earnings per share 1" /
    # "GAAP: $5.70 to $5.75 ...") when the label cell wraps a block element. Merge a
    # short metric-label fragment with an immediately following numeric value fragment.
    fragments: list[str] = []
    _idx = 0
    while _idx < len(raw_fragments):
        _frag = str(raw_fragments[_idx] or "").strip()
        if _frag and _idx + 1 < len(raw_fragments):
            _next = str(raw_fragments[_idx + 1] or "").strip()
            if (
                _next
                and len(_frag) <= 120
                and _normalise_metric(_frag) is not None
                and not _has_guidance_number(_frag)
                and _normalise_metric(_next) is None
                and _has_guidance_number(_next)
                and _period_from_text(_next) is None
            ):
                fragments.append(f"{_frag} {_next}")
                _idx += 2
                continue
        fragments.append(raw_fragments[_idx])
        _idx += 1
    kept: list[str] = []
    context = ""
    context_age = 99
    for raw in fragments:
        fragment = str(raw or "").strip()
        if not fragment:
            continue
        low = fragment.lower()
        is_cue = any(cue in low for cue in _EARNINGS_CUES) or "targets" in low
        if is_cue:
            context = fragment
            context_age = 0
        else:
            context_age += 1
        context_valid = bool(context) and context_age <= 6
        context_metric = _normalise_metric(context) if context_valid else None
        fragment_metric = _normalise_metric(fragment)
        qualitative = any(cue in low for cue in (*_ABANDON_CUES, *_REVISION_CUES, *_DEFINITION_CUES))
        inherited_prior = (
            bool(kept)
            and re.match(r"\s*(?:this|that)\b", fragment, re.IGNORECASE)
            and _PCT_RE.search(fragment)
            and re.search(r"\bprior\b.*(?:guidance|forecast|range|outlook)", fragment, re.IGNORECASE)
        )
        # Table-row inheritance only: a period-less fragment carrying its own metric may
        # inherit a recent guidance/target heading. A fragment with its own historical
        # period (e.g. a results highlight) is never kept on a heading's behalf alone.
        table_inherited = context_valid and fragment_metric is not None and _period_from_text(fragment) is None and _guidance_setting_period(fragment) is None
        # A qualitative withdrawal/revision/definition-change statement carrying its own
        # metric is kept on its own behalf: it is the only evidence of the update.
        qualitative_own = qualitative and fragment_metric is not None
        if not (is_cue or table_inherited or inherited_prior or qualitative_own):
            continue
        if fragment_metric is None and not (inherited_prior and context_metric is not None):
            continue
        if not (_has_guidance_number(fragment) or qualitative or inherited_prior):
            continue
        kept_fragment = fragment
        # Table rows inherit the period from a recent guidance/target heading (heading-like
        # context only, so a long prose quote is never prepended to an unrelated row).
        if table_inherited:
            context_lower = context.lower()
            heading_like = context.rstrip().endswith(":") or len(context) <= 160 or "table" in context_lower
            if heading_like and (_period_from_text(context) is not None or _guidance_setting_period(context) is not None):
                kept_fragment = f"{context[:240]} {fragment}"
        if kept_fragment not in kept:
            kept.append(kept_fragment)
    if not kept:
        return []
    record = {
        "text": ". ".join(kept),
        "published": published,
        "available_at": available_at or published,
        "source_url": source_url,
        "evidence_id": evidence_id or f"EARN_GUIDE_{published}",
        "locator": "Items 2.02 results of operations / forward-looking statements",
        "kind": "earnings_release",
    }
    if company_id:
        record["company_id"] = company_id
    return [record]


def _as_of_cutoff(as_of) -> datetime:
    """Point-in-time cutoff: a date-only ``as_of`` includes that whole day."""
    if isinstance(as_of, datetime):
        cutoff = as_of if as_of.tzinfo is not None else as_of.replace(tzinfo=UTC)
        return cutoff.astimezone(UTC)
    text = str(as_of or "").strip()
    if "T" in text:
        parsed = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
    day = datetime.fromisoformat(text[:10]).date()
    return datetime(day.year, day.month, day.day, 23, 59, 59, tzinfo=UTC)


def _sec_client(http):
    """Return a SecEdgarClient for a CachedHttpClient-like object (or pass one through)."""
    from invest.data.sec import SecEdgarClient

    if http is not None and hasattr(http, "fetch_submissions") and hasattr(http, "fetch_filing_document"):
        return http
    return SecEdgarClient(http)


def _acquire_guidance_core(cik, http, *, as_of: str, max_releases: int, max_documents: int, company_id: str | None) -> dict:
    """Shared bounded SEC earnings-release acquisition behind the public helpers."""
    from invest.data.sec import SecCompanySnapshot

    disclosures: list[dict] = []
    limitations: list[str] = []
    diagnostics: dict = {
        "cik": str(cik or ""),
        "as_of": str(as_of),
        "company_id": company_id,
        "forms_considered": ["8-K Item 2.02", "6-K"],
        "candidate_filings_before_as_of": 0,
        "filings_after_as_of_excluded": 0,
        "filings_selected": 0,
        "documents_fetched": 0,
        "documents_truncated": 0,
        "releases_with_guidance": 0,
        "requests_used": 0,
        "source_unavailable": False,
        "truncated": False,
    }
    if http is None or not cik:
        diagnostics["source_unavailable"] = True
        return {"disclosures": [], "evidence": [], "limitations": ["guidance acquisition skipped: no http client or CIK"], "diagnostics": diagnostics}
    max_releases = max(0, int(max_releases or 0))
    max_documents = max(0, int(max_documents or 0))
    entity_name = ""
    try:
        sec = _sec_client(http)
        submissions, _resp = sec.fetch_submissions(cik)
        diagnostics["requests_used"] += 1
        entity_name = str(submissions.get("name") or "") if isinstance(submissions, dict) else ""
        snapshot = SecCompanySnapshot({"cik": cik, "submissions": submissions})
        cutoff = _as_of_cutoff(as_of)
        candidates = []
        for filing in snapshot.filings:
            if filing.form not in ("8-K", "6-K"):
                continue
            # Item 2.02 = results of operations (earnings release, Exhibit 99.1).
            # 6-K reports are furnished earnings reports for foreign private issuers and carry
            # no Item field, so every 6-K is a candidate (bounded below).
            if filing.form == "8-K" and "2.02" not in str(filing.items or ""):
                continue
            if filing.accepted_at > cutoff:
                diagnostics["filings_after_as_of_excluded"] += 1
                continue
            candidates.append(filing)
        diagnostics["candidate_filings_before_as_of"] = len(candidates)
        # Fetch the most recent releases first so a document budget truncates the oldest
        # history, never the current guidance. Extraction is re-sorted chronologically below.
        candidates.sort(key=lambda f: (f.accepted_at, f.accession), reverse=True)
        selected = candidates[:max_releases]
        diagnostics["filings_selected"] = len(selected)
        if len(candidates) > len(selected):
            diagnostics["truncated"] = True
            limitations.append(f"guidance acquisition bounded to the {len(selected)} most recent of {len(candidates)} candidate release(s) at/before {str(as_of)[:10]}")
        documents_fetched = 0
        fetch_failures = 0
        for filing in selected:
            if documents_fetched >= max_documents:
                diagnostics["documents_truncated"] += 1
                diagnostics["truncated"] = True
                continue
            published = filing.filing_date.isoformat()
            available_at = filing.accepted_at.astimezone(UTC).isoformat().replace("+00:00", "Z")
            counter = {"requests": 0}
            documents = _release_documents(sec, cik, filing, counter=counter)
            diagnostics["requests_used"] += int(counter.get("requests") or 0)
            accession_nodash = str(filing.accession).replace("-", "")
            for document in documents:
                if documents_fetched >= max_documents:
                    diagnostics["documents_truncated"] += 1
                    diagnostics["truncated"] = True
                    break
                documents_fetched += 1
                diagnostics["requests_used"] += 1
                try:
                    body, _resp_doc = sec.fetch_filing_document(cik, filing.accession, document)
                except Exception:  # pylint: disable=broad-except
                    fetch_failures += 1
                    continue
                doc_url = f"https://www.sec.gov/Archives/edgar/data/{int(str(cik))}/{accession_nodash}/{document}"
                try:
                    records = extract_earnings_guidance(
                        body.decode("utf-8", "ignore"),
                        published=published,
                        source_url=doc_url,
                        evidence_id=f"EARN_{filing.accession}",
                        company_id=company_id,
                        available_at=available_at,
                    )
                except Exception as exc:  # pylint: disable=broad-except
                    limitations.append(f"guidance parse error in {filing.accession}: {type(exc).__name__}: {exc}")
                    continue
                for record in records:
                    record.update(
                        {
                            "available_at": available_at,
                            "published_at": published,
                            "filed": published,
                            "accession": filing.accession,
                            "form": filing.form,
                            "items": filing.items or "",
                            "primary_document": filing.primary_document,
                            "document": document,
                            "entity_name": entity_name,
                            "locator": f"{filing.form}{' Item ' + filing.items if filing.items else ''} exhibit {document} accession {filing.accession}",
                        }
                    )
                    disclosures.append(record)
        diagnostics["documents_fetched"] = documents_fetched
        if diagnostics["documents_truncated"]:
            limitations.append(f"guidance acquisition document budget exhausted: {diagnostics['documents_truncated']} candidate document(s) not fetched (max_documents={max_documents})")
        if fetch_failures:
            limitations.append(f"{fetch_failures} earnings-release document(s) could not be fetched from SEC cache/provider; guidance may be incomplete")
    except Exception as exc:  # pylint: disable=broad-except
        diagnostics["source_unavailable"] = True
        limitations.append(f"guidance acquisition error: {type(exc).__name__}")
    # Unique evidence ids if one filing furnished guidance in two documents.
    seen_ids: dict[str, int] = {}
    for record in disclosures:
        base_id = str(record.get("evidence_id") or "EARN")
        seen_ids[base_id] = seen_ids.get(base_id, 0) + 1
        if seen_ids[base_id] > 1:
            record["evidence_id"] = f"{base_id}_{seen_ids[base_id]}"
    disclosures.sort(key=lambda r: (str(r.get("published") or ""), str(r.get("evidence_id") or "")))
    diagnostics["releases_with_guidance"] = len({str(r.get("accession") or r.get("evidence_id")) for r in disclosures})
    diagnostics["entity_name"] = entity_name
    evidence = [_guidance_evidence_record(record, cik=cik) for record in disclosures]
    if not disclosures:
        limitations.append("no explicit quantitative guidance parsed from acquired earnings releases")
    return {"disclosures": disclosures, "evidence": evidence, "limitations": limitations, "diagnostics": diagnostics}


def _guidance_evidence_record(disclosure: dict, *, cik) -> dict:
    """Adapt a guidance disclosure to the shared evidence-record shape."""
    text = str(disclosure.get("text") or "")
    source_url = disclosure.get("source_url")
    return {
        "evidence_id": disclosure.get("evidence_id"),
        "company_id": disclosure.get("company_id"),
        "kind": "earnings_release_excerpt",
        "provider": "SEC EDGAR",
        "publisher": f"SEC EDGAR / {disclosure.get('entity_name') or 'issuer filing'}",
        "source_url": source_url,
        "url": source_url,
        "locator": disclosure.get("locator"),
        "available_at": disclosure.get("available_at") or disclosure.get("published"),
        "published_at": disclosure.get("published"),
        "filed": disclosure.get("filed") or disclosure.get("published"),
        "retrieved_at": "",
        "digest": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "rights": "SEC public filing exhibit; bounded excerpt",
        "text": text,
        "metadata": {
            "accession": disclosure.get("accession"),
            "form": disclosure.get("form"),
            "items": disclosure.get("items"),
            "primary_document": disclosure.get("primary_document"),
            "document": disclosure.get("document"),
            "cik": str(cik or ""),
            "company_id": disclosure.get("company_id"),
            "numeric_use_allowed": True,
            "guidance_acquisition": "sec_earnings_release",
            "unit": "usd_millions_or_pct_as_stated",
        },
    }


def acquire_guidance_disclosures(cik, *, http, as_of: str, max_releases: int = 40, max_documents: int | None = None, company_id: str | None = None) -> dict:
    """Acquire 8-K Item 2.02 / 6-K earnings releases up to ``as_of`` and build guidance disclosures.

    Returns ``{disclosures, evidence, releases_retrieved, limitations, diagnostics}``. Only
    filings accepted at/before ``as_of`` are fetched (a date-only ``as_of`` includes that day).
    Missing/None http degrades to an empty result with an honest limitation. Public filings
    only; text treated as untrusted.
    """
    core = _acquire_guidance_core(
        cik,
        http,
        as_of=str(as_of),
        max_releases=max_releases,
        max_documents=(max_releases * 3 if max_documents is None else max_documents),
        company_id=company_id,
    )
    return {
        "disclosures": core["disclosures"],
        "evidence": core["evidence"],
        "releases_retrieved": int(core["diagnostics"].get("releases_with_guidance") or 0),
        "limitations": core["limitations"],
        "diagnostics": core["diagnostics"],
    }


def _release_documents(sec, cik, filing, *, counter: dict | None = None, limit: int = 3) -> list[str]:
    """Return exhibit documents (99.x) of an earnings 8-K/6-K, else its primary document."""
    import re as _re  # pylint: disable=import-outside-toplevel

    accession = filing.accession.replace("-", "")
    index_url = f"https://www.sec.gov/Archives/edgar/data/{int(str(cik))}/{accession}/index.json"
    docs = []
    try:
        if counter is not None:
            counter["requests"] = int(counter.get("requests") or 0) + 1
        response = sec.http.get(index_url)
        if response.status == 200:
            for item in response.json().get("directory", {}).get("item", []):
                name = str(item.get("name") or "")
                if _re.search(r"(?:ex[\-_]?|exhibit[\-_]?)99\.?[0-9]?", name, re.IGNORECASE) and name.lower().endswith((".htm", ".html", ".txt")):
                    docs.append(name)
    except Exception:  # pylint: disable=broad-except
        docs = []
    if not docs:
        docs.append(filing.primary_document)
    return docs[: max(0, int(limit))]


def build_ledger_from_cik(
    cik,
    *,
    http,
    as_of: str,
    metrics_series: dict,
    currency: str | None = None,
    include_quarters: bool = True,
    max_releases: int = 40,
    max_documents: int | None = None,
    company_id: str | None = None,
) -> dict:
    """Acquire earnings-release guidance and build the ledger input (commitments + limitations)."""
    acq = acquire_guidance_disclosures(cik, http=http, as_of=as_of, max_releases=max_releases, max_documents=max_documents, company_id=company_id)
    series = metrics_series
    limitations = list(acq["limitations"])
    if include_quarters:
        q = acquire_quarterly_series(cik, http=http, as_of=as_of)
        series = enrich_metrics_series_with_quarters(metrics_series, q["quarterly"])
        limitations.extend(q["limitations"])
    commitments = extract_commitments(acq["disclosures"], metrics_series=series, as_of=str(as_of)[:10], currency=currency)
    return {
        "commitments": commitments,
        "evidence": acq.get("evidence") or [],
        "diagnostics": acq.get("diagnostics") or {},
        "sources": sorted({d.get("source_url") for d in acq["disclosures"] if d.get("source_url")}),
        "releases_retrieved": acq["releases_retrieved"],
        "limitations": limitations,
        "as_of": str(as_of),
    }


def acquire_guidance_evidence(
    cik,
    http_client=None,
    *,
    as_of,
    cache_dir=None,
    max_documents: int = 24,
    max_releases: int = 16,
    subject_id: str | None = None,
    company_id: str | None = None,
    metrics_series: dict | None = None,
    currency: str | None = None,
    include_quarters: bool = False,
    http=None,
) -> dict:
    """Acquire point-in-time SEC earnings guidance evidence for one issuer (free source only).

    Bounded, deterministic acquisition intended for direct orchestrator wiring: fetches the
    most recent ``max_releases`` 8-K Item 2.02 / 6-K filings accepted at/before ``as_of``
    (at most ``max_documents`` exhibit documents) through the caller's ``http_client``
    (a ``CachedHttpClient`` is built from ``cache_dir`` only when no client is supplied),
    extracts quantitative guidance commitments with :func:`extract_commitments` (the same
    path used for in-evidence guidance — no duplicate extraction), and returns::

        {
          "evidence":    [evidence-record-shaped earnings-release excerpts owned by the subject],
          "disclosures": [ledger-input disclosure records for the same excerpts],
          "commitments": [parsed ledger commitments incl. point-in-time history/revisions],
          "diagnostics": {cik, as_of, company_id, requests_used, documents_fetched,
                          documents_truncated, filings_after_as_of_excluded,
                          commitment_count, commitment_metrics, evaluated_count,
                          eligible_count, credibility, credibility_minimum_evaluated,
                          source_unavailable, truncated, ...},
          "limitations": [...],
        }

    ``company_id``/``subject_id`` stamps subject ownership on the returned evidence so it
    passes :func:`~invest.analysis.evidence_scope.subject_evidence` for that subject; when
    neither is given the owner defaults to ``cik<digits>``. Credibility stays ``None``
    (withheld) whenever fewer than three commitments can be evaluated against realised
    actuals. Filings accepted after ``as_of`` are never fetched.
    """
    owner = str(subject_id or company_id or "").strip().lower() or None
    if owner is None and cik:
        owner = f"cik{int(str(cik))}" if str(cik).strip().isdigit() else str(cik).strip()
    client = http_client if http_client is not None else http
    limitations: list[str] = []
    if client is None and cache_dir is not None:
        try:
            from pathlib import Path

            from invest.config import sec_user_agent
            from invest.data.http import CachedHttpClient

            client = CachedHttpClient(cache_dir=Path(cache_dir), user_agent=sec_user_agent())
        except Exception as exc:  # pylint: disable=broad-except
            limitations.append(f"guidance SEC http client could not be built from cache_dir: {type(exc).__name__}")
            client = None
    if client is None:
        diagnostics = {
            "cik": str(cik or ""),
            "as_of": str(as_of),
            "company_id": owner,
            "forms_considered": ["8-K Item 2.02", "6-K"],
            "candidate_filings_before_as_of": 0,
            "filings_after_as_of_excluded": 0,
            "filings_selected": 0,
            "documents_fetched": 0,
            "documents_truncated": 0,
            "releases_with_guidance": 0,
            "requests_used": 0,
            "source_unavailable": True,
            "truncated": False,
            "commitment_count": 0,
            "commitment_metrics": [],
            "evaluated_count": 0,
            "hits": 0,
            "eligible_count": 0,
            "credibility": None,
            "credibility_minimum_evaluated": 3,
        }
        limitations.append("guidance acquisition skipped: no http client or cache_dir supplied")
        return {"evidence": [], "disclosures": [], "commitments": [], "diagnostics": diagnostics, "limitations": limitations}
    core = _acquire_guidance_core(
        cik,
        client,
        as_of=str(as_of),
        max_releases=max_releases,
        max_documents=max_documents,
        company_id=owner,
    )
    limitations.extend(core["limitations"])
    diagnostics = dict(core["diagnostics"])
    series = metrics_series or {}
    if include_quarters:
        quarterly = acquire_quarterly_series(cik, http=client, as_of=str(as_of))
        series = enrich_metrics_series_with_quarters(series, quarterly.get("quarterly") or {})
        limitations.extend(quarterly.get("limitations") or [])
        diagnostics["requests_used"] = int(diagnostics.get("requests_used") or 0) + int(quarterly.get("requests_used") or 1)
    commitments = extract_commitments(core["disclosures"], metrics_series=series, as_of=str(as_of)[:10], currency=currency)
    # Eligible = comparable targets only (same rule as analysis.guidance): level/reported-growth,
    # reported-basis-compatible, not FX-neutral, not a scenario/historical annotation.
    eligible_commitments = [
        item
        for item in commitments
        if item.get("change_type") in {"level", "growth_reported"}
        and str(item.get("basis") or "") != "fx_neutral"
        and item.get("role") not in {"scenario_assumption", "historical_actual"}
        and accounting_basis_compatible(item.get("accounting_basis") or "reported", "reported")[0]
    ]
    evaluation = evaluate_commitments(eligible_commitments)
    counts = evaluation.get("counts") or {}
    evaluated = int(counts.get("evaluated") or 0)
    hits = int(counts.get("hits") or 0)
    eligible = len(eligible_commitments)
    credibility = round((hits + 1) / (evaluated + 2), 4) if evaluated >= 3 else None
    diagnostics.update(
        {
            "commitment_count": len(commitments),
            "commitment_metrics": sorted({str(c.get("metric")) for c in commitments if c.get("metric")}),
            "evaluated_count": evaluated,
            "hits": hits,
            "eligible_count": eligible,
            "credibility": credibility,
            "credibility_minimum_evaluated": 3,
        }
    )
    if commitments and evaluated < 3:
        limitations.append(f"guidance credibility withheld: {evaluated} evaluated commitment(s), fewer than 3 required")
    return {
        "evidence": core["evidence"],
        "disclosures": core["disclosures"],
        "commitments": commitments,
        "diagnostics": diagnostics,
        "limitations": limitations,
    }


# --- quarterly actuals from SEC XBRL (point-in-time) --------------------------------------

_QUARTERLY_TAGS = {
    "revenue": (("us-gaap", "RevenueFromContractWithCustomerExcludingAssessedTax"), ("us-gaap", "Revenues"), ("us-gaap", "SalesRevenueNet")),
    "gross_profit": (("us-gaap", "GrossProfit"),),
    "cogs": (("us-gaap", "CostOfGoodsAndServicesSold"), ("us-gaap", "CostOfRevenue")),
    "operating_income": (("us-gaap", "OperatingIncomeLoss"),),
    "net_income": (("us-gaap", "NetIncomeLoss"),),
}


def acquire_quarterly_series(cik, *, http, as_of: str) -> dict:
    """Extract recent quarterly metric series (period_end -> value, millions) from companyfacts.

    Point-in-time: only facts whose filing date is on/before ``as_of`` are kept. Returns
    ``{"quarterly": {metric: [(period_end, value_millions), ...]}, "limitations": [...]}``.
    """
    if http is None or not cik:
        return {"quarterly": {}, "limitations": ["quarterly actuals unavailable: no http/CIK"]}
    try:
        sec = _sec_client(http)
        facts, _ = sec.fetch_companyfacts(cik)
    except Exception as exc:  # pylint: disable=broad-except
        return {"quarterly": {}, "limitations": [f"quarterly actuals error: {type(exc).__name__}"]}
    cutoff = str(as_of)[:10]
    quarterly: dict[str, list] = {}
    gaap = (facts.get("facts") or {}).get("us-gaap") or {}
    ifrs = (facts.get("facts") or {}).get("ifrs-full") or {}
    for metric, candidates in _QUARTERLY_TAGS.items():
        collected: dict[str, float] = {}
        for _taxonomy, tag in candidates:
            node = gaap.get(tag) or ifrs.get(tag)
            if not node:
                continue
            units = node.get("units") or {}
            for unit_rows in units.values():
                for record in unit_rows:
                    start = record.get("start")
                    end = record.get("end")
                    filed = record.get("filed")
                    if not (start and end and filed) or filed > cutoff:
                        continue
                    try:
                        from datetime import date as _date

                        days = (_date.fromisoformat(end) - _date.fromisoformat(start)).days
                    except ValueError:
                        continue
                    if 80 <= days <= 100:
                        collected[end] = float(record.get("val")) / 1_000_000.0
        if collected:
            quarterly[metric] = sorted(collected.items())
    limitations = [] if quarterly.get("revenue") else ["no quarterly revenue facts available by cutoff"]
    return {"quarterly": quarterly, "limitations": limitations}


def enrich_metrics_series_with_quarters(metrics_series: dict, quarterly: dict) -> dict:
    """Add quarter-end points to the annual series so quarter commitments can reconcile.

    Existing annual points are preserved; quarter points are merged and de-duplicated by
    period_end. Gross-margin quarters are derived from gross_profit/cogs when revenue exists.
    """

    def _norm(point):
        # normalise to (period_end, value, basis); annual points from history are "annual".
        if len(point) >= 3:
            return (str(point[0]), point[1], point[2])
        return (str(point[0]), point[1], "annual")

    merged = {metric: [_norm(p) for p in points] for metric, points in (metrics_series or {}).items()}
    rev_q = dict(quarterly.get("revenue") or [])
    for metric, points in quarterly.items():
        merged.setdefault(metric, [])
        existing = {(p[0], p[2]) for p in merged[metric]}
        for period_end, value in points:
            if (period_end, "quarter") not in existing:
                merged[metric].append((period_end, value, "quarter"))
    # quarterly operating margin for margin commitments
    op_q = dict(quarterly.get("operating_income") or [])
    if op_q and rev_q:
        merged.setdefault("operating_margin", [])
        existing = {(p[0], p[2]) for p in merged["operating_margin"]}
        for period_end, op_income in op_q.items():
            revenue = rev_q.get(period_end)
            if revenue and (period_end, "quarter") not in existing:
                merged["operating_margin"].append((period_end, op_income / revenue, "quarter"))
    for metric in merged:
        merged[metric].sort(key=lambda p: str(p[0]))
    return merged
