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

import re

from ..analysis.evidence_scope import SUBJECT, classify_evidence_scope, subject_evidence
from .ledger import accounting_basis_compatible, normalise_accounting_basis

# Guidance phrases -> (metric key, period kind). Metric keys are the canonical context keys
# used by the presentation layer; ledger metrics are named per the ledger contract
# (revenue_growth, operating_income_growth, operating_margin, capex, revenue, eps, fcf,
# operating_cash_flow, operating_income). Specific patterns come before the generic ones so a
# consumer iterating the mapping sees "operating income growth" before "operating income".
GUIDANCE_CUES = {
    "revenue_growth": (r"revenue\s+growth|sales\s+growth|top[- ]line\s+growth", "growth"),
    "operating_income_growth": (r"operating\s+(?:income|profit)\s+growth|\bebit\s+growth\b", "growth"),
    "gross_margin": (r"gross\s+margin", "level"),
    "operating_margin": (r"(?:operating\s+)?margin(?:\s+(?:guidance|outlook|target|range))?", "level"),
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
_ABANDON_CUES = ("no longer", "withdraw", "abandon", "discontinue guidance")
_RANGE_RE = re.compile(r"(-?\d+(?:\.\d+)?)\s*(?:%|percent)\s*(?:to|-|\u2013|and)\s*(-?\d+(?:\.\d+)?)\s*(?:%|percent)", re.IGNORECASE)
_PCT_RE = re.compile(r"([+-]?(?:\d+(?:\.\d+)?|\.\d+))\s*(?:%|percent\b)", re.IGNORECASE)
_BPS_RE = re.compile(r"([+-]?(?:\d+(?:\.\d+)?|\.\d+))\s*(?:bps|basis\s+points?)\b", re.IGNORECASE)
_PP_RE = re.compile(r"([+-]?(?:\d+(?:\.\d+)?|\.\d+))\s*percentage\s+points?\b", re.IGNORECASE)
_UNIT = r"(billion|million|bn|mn|b|m)"
_ABS_RE = re.compile(rf"\$?\s*(-?\d+(?:\.\d+)?)\s*{_UNIT}\b", re.IGNORECASE)
_ABS_RANGE_RE = re.compile(
    rf"(?:between|from|of|approximately|about|around|~)?\s*\$?\s*(-?\d+(?:\.\d+)?)\s*{_UNIT}?\s*(?:to|-|\u2013|and)\s*\$?\s*(-?\d+(?:\.\d+)?)\s*{_UNIT}\b",
    re.IGNORECASE,
)
_PLAIN_USD_RANGE_RE = re.compile(r"\$\s*(-?\d+(?:\.\d+)?)\s*(?:to|-|\u2013|and)\s*\$?\s*(-?\d+(?:\.\d+)?)\b", re.IGNORECASE)
_PLAIN_USD_RE = re.compile(r"\$\s*(-?\d+(?:\.\d+)?)\b", re.IGNORECASE)
_MIN_QUALIFIER_RE = re.compile(r"(?:at\s+least|no\s+less\s+than|minimum\s+of)\s*$", re.IGNORECASE)
_MAX_QUALIFIER_RE = re.compile(r"(?:at\s+most|no\s+more\s+than|up\s+to|not\s+more\s+than)\s*$", re.IGNORECASE)
_MIN_SUFFIX_RE = re.compile(r"^\s*(?:\+|or\s+(?:more|greater|higher|better))", re.IGNORECASE)
_MAX_SUFFIX_RE = re.compile(r"^\s*(?:or\s+(?:less|lower)|maximum)", re.IGNORECASE)
_APPROX_QUALIFIER_RE = re.compile(r"(?:about|approximately|around|roughly|near|~)\s*$", re.IGNORECASE)
_BILLION_CUR = re.compile(
    r"(?:revenue|net sales|sales|total revenue|capex|capital expenditures|free cash flow|operating cash flow|operating income|earnings per share|\beps\b)",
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
    if re.search(r"revenue\s+growth|sales\s+growth|(?:top|revenue)[- ]line\s+growth", label):
        return "revenue_growth"
    if re.search(r"operating\s+(?:income|profit)\s+growth|\bebit\s+growth\b", label):
        return "operating_income_growth"
    if re.search(r"operating\s+margin", label):
        return "operating_margin"
    if re.search(r"gross\s+margin", label):
        return "gross_margin"
    # "2026 margin guidance includes ..." is operating-margin guidance; gross margin was matched
    # above and must not be reclassified.
    if re.search(r"(?:operating\s+)?margin\s+(?:guidance|outlook|target|range|expectation)|\b(?:operating|profit)\s+margin\b", label):
        return "operating_margin"
    if re.search(r"earnings\s+per\s+share|\beps\b", label):
        return "eps"
    if re.search(r"free\s+cash\s+flow|\bfcf\b", label):
        return "fcf"
    if re.search(r"operating\s+cash\s+flow|cash\s+flow\s+from\s+operations", label):
        return "operating_cash_flow"
    if re.search(r"capital\s+expenditures?|\bcapex\b", label):
        return "capex"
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
        (r"(first|second|third|fourth)\s+quarter\s+(?:of\s+)?(?:fiscal\s+)?(20\d{2})", "quarter_first"),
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


_PCT_METRICS = frozenset({"revenue_growth", "operating_income_growth", "operating_margin", "gross_margin"})
_CURRENCY_METRICS = frozenset({"revenue", "capex", "fcf", "eps", "operating_cash_flow", "operating_income"})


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
    if not pct_metric and (currency_metric or dollar_context):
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


_RESULT_CUES = ("announced the following results", "today announced", "reported revenues", "results for the", "compared to the corresponding period")


def _is_result_statement(text: str) -> bool:
    low = text.lower()
    return any(cue in low for cue in _RESULT_CUES)


def _looks_like_guidance(text: str) -> bool:
    low = text.lower()
    return any(cue in low for cue in _FUTURE_CUES)


_METRIC_LABELS = (
    "revenue growth|sales growth|operating income growth|operating profit growth|revenue|net sales|total revenue|"
    "gross margin|operating margin|operating expenses|earnings per share|eps|free cash flow|fcf|operating cash flow|"
    "capital expenditures|capex|operating income|operating profit"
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
        opener_match = re.match(r"^(.*?(?:guidance|outlook)[^:]{0,120}:)\s*", chunk, flags=re.IGNORECASE)
        opener = opener_match.group(1).strip() if opener_match else None
        block = chunk[opener_match.end() :] if opener_match else chunk
        parts = [p.strip() for p in _METRIC_LABEL_RE.split(block) if p.strip()]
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
        comparison = _CHANGE_COMPARISON_RE.search(segment_after)
        prior = bool(comparison and re.search(r"\bprior\b.*(?:guidance|forecast|range|outlook)", segment_after, re.IGNORECASE))
        # An FX-basis qualifier may precede the figure ("constant currency revenue growth of 10%")
        # or trail it after a comma ("revenue growth of 10%, on a constant-currency basis").
        basis_text = segment_before + " " + _qualifier_window(after)
        fx = bool(_FX_RE.search(basis_text))
        ambiguous_basis = bool(_AMBIGUOUS_BASIS_RE.search(basis_text))
        growth = bool(re.search(r"\bgrowth\b", segment_before, re.IGNORECASE))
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
        elif percent and re.search(r"contribut", local, re.IGNORECASE):
            change_type = "growth_contribution"
        elif percent and fx and (growth or re.search(r"\bgrowth\b", sentence, re.IGNORECASE)):
            change_type = "growth_fx_neutral"
        elif percent and ambiguous_basis and (growth or re.search(r"\bgrowth\b", sentence, re.IGNORECASE)):
            # Organic/comparable/pro-forma growth is not reported-currency growth: keep it but do
            # not pretend it can be reconciled with a GAAP actual.
            change_type = "growth_basis_unstated"
        elif percent and growth:
            change_type = "growth_reported"
        elif not percent or (metric in {"operating_margin", "gross_margin"} and re.search(r"\bmargin\b\s*(?:guidance\s*)?(?:of|between|:|is|at)\b", segment_before, re.IGNORECASE)):
            change_type = "level"
        else:
            continue
        if change_type.startswith("growth_") and change_type != "growth_contribution":
            metric = metric if metric.endswith("_growth") else metric + "_growth"
            if metric not in {"revenue_growth", "operating_income_growth"}:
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
        if re.search(r"\b(?:scenario|assuming|assume|hypothetical)\b", local, re.IGNORECASE):
            role = "scenario_assumption"
        if change_type == "growth_fx_neutral" or (change_type == "level" and fx):
            basis_value = "fx_neutral"
        elif change_type == "growth_basis_unstated":
            basis_value = "unstated"
        elif change_type == "growth_reported":
            basis_value = "yoy"
        else:
            basis_value = "reported"
        result.append(
            {
                **parsed,
                "low": low,
                "high": high,
                "unit": unit,
                "metric": metric,
                "period": period,
                "currency": currency or ("USD" if "$" in match.group() else None),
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
    commitments: dict[tuple[str, str, str, str, str], dict] = {}
    for record in disclosures or []:
        published = str(record.get("published") or "")[:10]
        if not published or published > as_of:
            continue
        text = str(record.get("text") or "")
        setting_period = _guidance_setting_period(text)  # "guidance for its fiscal 2016 second quarter" -> Q22016
        low_text = text.lower()
        guidance_present = bool(re.search(r"(providing|reiterat\w*|raising|lowering|maintain\w*)\s+(?:the\s+)?(?:following\s+)?guidance|guidance\s+for\s+its|outlook\s+for", low_text))
        sentence_iter = _split_guidance_blocks([chunk.strip() for chunk in re.split(r"(?<=;)\s+|(?<=[.!?])\s+(?=[A-Z])|\n|\s{2,}", text) if chunk and chunk.strip()])
        block_period = setting_period
        years = set(re.findall(r"\b20\d{2}\b", text))
        shared_period = _period_from_text(text) if len(years) == 1 else None
        context_metric = None
        context_period = None
        context_guidance = False
        for sentence in sentence_iter:
            # A new "guidance for ... quarter/year" opener updates the period for following figures.
            opener = _guidance_setting_period(sentence)
            if opener:
                block_period = opener
            metric = _normalise_metric(sentence)
            if _is_result_statement(sentence):
                continue
            inherited = bool(re.match(r"\s*(?:this|that)\b", sentence, re.IGNORECASE))
            if not (_looks_like_guidance(sentence) or guidance_present or (inherited and context_guidance)):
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
                target_type = "growth_reported" if metric.endswith("_growth") else "level"
                for key, existing in commitments.items():
                    if key[:3] == (metric, period, target_type):
                        _apply_qualitative_update(existing, sentence, published)
                continue
            for parsed in observations:
                _record_observation(commitments, parsed, sentence, record, published)

    result = []
    cutoff = str(as_of)[:10]
    for commitment in commitments.values():
        commitment.pop("_source_published", None)
        if commitment["change_type"] in {"level", "growth_reported"}:
            _reconcile_actual(commitment, metrics_series, cutoff=cutoff)
        result.append(commitment)
    result.sort(key=lambda c: (c["period"], c["metric"], c["change_type"], str(c.get("accounting_basis") or ""), str(c.get("basis") or "")))
    return result


def _commitment_key(parsed: dict) -> tuple[str, str, str, str, str]:
    """Identity of a commitment: metric/period/change type plus the normalised bases.

    The accounting basis and the FX basis are part of the identity, so GAAP and non-GAAP guidance
    (or reported-currency and constant-currency targets) for the same metric/period coexist as
    separate commitments instead of one absorbing the other as a "revision". An unstated
    accounting basis is grouped with reported, matching :func:`ledger.accounting_basis_compatible`
    (which reconciles unstated guidance against reported actuals), so an explicit GAAP restatement
    still merges into the original commitment.
    """
    return (
        parsed["metric"],
        parsed["period"],
        parsed["change_type"],
        normalise_accounting_basis(parsed["accounting_basis"]) or "reported",
        "fx_neutral" if parsed["basis"] == "fx_neutral" else "reported",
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
        }
    else:
        commitment = commitments[key]
        if published < commitment["_source_published"]:
            return
        revision = {"date": published, "low": low, "high": high, "bound": parsed["bound"], "directional": bool(parsed["directional"])}
        if unit != commitment["original"].get("unit"):
            revision["definition"] = metric + "_unit_changed"
        if any(cue in sentence.lower() for cue in _REVISION_CUES):
            revision["kind"] = "revision"
        if any(cue in sentence.lower() for cue in _ABANDON_CUES):
            commitment["abandoned"] = True
        if any(cue in sentence.lower() for cue in _SHOCK_CUES):
            commitment["external_shock"] = True
        if revision["low"] != commitment["original"]["low"] or revision["high"] != commitment["original"]["high"]:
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
    if _period_after_cutoff(period, cutoff):
        return
    series = metrics_series.get(metric) or []
    actual = _series_value_for_period(series, period)
    if actual is None:
        # derive growth/level from base metrics for FY periods if a direct series is absent.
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


def _period_after_cutoff(period: str, cutoff: str) -> bool:
    """True when the outcome of ``period`` was not yet observable by ``cutoff`` (+ reporting lag)."""
    if not cutoff:
        return False
    import datetime as _dt  # pylint: disable=import-outside-toplevel

    try:
        cutoff_date = _dt.date.fromisoformat(str(cutoff)[:10])
    except ValueError:
        return False
    period_end = None
    if period.startswith("FY"):
        period_end = _dt.date(int(period[2:]), 12, 31)
    else:
        match = re.match(r"Q([1-4])(\d{4})", period)
        if match:
            month = int(match.group(1)) * 3
            last_day = {3: 31, 6: 30, 9: 30, 12: 31}[month]
            period_end = _dt.date(int(match.group(2)), month, last_day)
    if period_end is None:
        return False
    observable = period_end + _dt.timedelta(days=_REPORTING_LAG_DAYS)
    return observable > cutoff_date


def _derive_quarter_actual(metric, period, metrics_series):
    import datetime as _dt  # pylint: disable=import-outside-toplevel

    year = int(period[1:5])
    month_end = {1: (1, 31), 2: (3, 31), 3: (6, 30), 4: (9, 30)}[int(period[1])]
    # Find the closest annual/quarter row to the quarter end within the same year.
    candidates = []
    for row in metrics_series.get(metric) or []:
        try:
            d = _dt.date.fromisoformat(str(row[0])[:10])
        except ValueError:
            continue
        if d.year == year and row[1] is not None:
            # tolerate fiscal quarter ends that fall within ~45 days of the calendar quarter end.
            candidates.append((abs((d.month - month_end[0]) * 30 + (d.day - month_end[1])), float(row[1])))
    if candidates:
        candidates.sort()
        distance, value = candidates[0]
        if distance <= 60:
            return value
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
    q2 = re.search(r"guidance\s+for\s+(?:the\s+)?(first|second|third|fourth)\s+quarter\s+of\s+(?:fiscal\s+)?(20\d{2})", flat)
    if q2:
        return f"Q{_ORDINAL[q2.group(1)]}{q2.group(2)}"
    fy = re.search(r"(?:full[- ]year|fiscal[- ]year|fiscal)\s+(20\d{2})[^.]{0,40}(?:guidance|outlook|expect)", lower)
    if fy:
        return f"FY{fy.group(1)}"
    fy2 = re.search(r"(?:guidance|outlook)\s+for\s+(?:the\s+)?(?:full[- ]year|fiscal[- ]year|fiscal)\s+(20\d{2})", lower)
    if fy2:
        return f"FY{fy2.group(1)}"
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


__all__ = ["GUIDANCE_CUES", "build_ledger_inputs", "disclosures_from_records", "extract_commitments"]


# --- earnings-release (8-K Item 2.02 / 6-K exhibit) acquisition --------------------------

_EARNINGS_CUES = ("expect", "outlook", "guidance", "anticipate", "target", "full-year", "full year", "we project", "we believe")


def _html_to_text(html: str) -> str:
    """Strip tags/scripts/styles and normalise whitespace from a filing document (untrusted)."""
    import re as _re  # pylint: disable=import-outside-toplevel

    text = _re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", html or "")
    text = _re.sub(r"(?s)<[^>]+>", " ", text)
    text = text.replace("&#160;", " ").replace("&nbsp;", " ").replace("&amp;", "&")
    text = _re.sub(r"&#x([0-9a-fA-F]+);", " ", text)
    text = _re.sub(r"&#(\d+);", " ", text)
    return _re.sub(r"[ \t\r\f\v]+", " ", text)


def extract_earnings_guidance(text: str, *, published: str, source_url: str | None = None, evidence_id: str | None = None, max_length: int = 200_000) -> list[dict]:
    """Extract disclosure records from an earnings-release document for :func:`extract_commitments`.

    Only sentences that carry both a forward-looking cue and a numeric guidance phrase are kept,
    so the downstream extractor stays conservative. Returns ``[{text, published, source_url,
    evidence_id, kind}]``.
    """
    body = _html_to_text(text)[:max_length]
    # split into sentences; keep forward-looking sentences only.
    sentences = re.split(r"(?<=[.;])\s+(?=[A-Z(])", body)
    kept = []
    for sentence in sentences:
        low = sentence.lower()
        if kept and re.match(r"\s*(?:this|that)\b", sentence, re.IGNORECASE) and _PCT_RE.search(sentence) and re.search(r"\bprior\b.*(?:guidance|forecast|range|outlook)", sentence, re.IGNORECASE):
            kept.append(sentence.strip())
            continue
        if not any(cue in low for cue in _EARNINGS_CUES):
            continue
        if not (_RANGE_RE.search(sentence) or _PCT_RE.search(sentence) or _BPS_RE.search(sentence) or _ABS_RE.search(sentence)):
            continue
        if _normalise_metric(sentence) is None:
            continue
        kept.append(sentence.strip())
    if not kept:
        return []
    return [
        {
            "text": " ".join(kept),
            "published": published,
            "source_url": source_url,
            "evidence_id": evidence_id or f"EARN_GUIDE_{published}",
            "locator": "Items 2.02 results of operations / forward-looking statements",
            "kind": "earnings_release",
        }
    ]


def acquire_guidance_disclosures(cik, *, http, as_of: str, max_releases: int = 40) -> dict:
    """Acquire 8-K Item 2.02 earnings releases up to ``as_of`` and build guidance disclosures.

    Returns ``{disclosures, releases_retrieved, limitations}``. Missing/None http degrades to an
    empty result with an honest limitation. Public filings only; text treated as untrusted.
    """
    from datetime import UTC, datetime

    from invest.data.sec import SecCompanySnapshot, SecEdgarClient

    disclosures: list[dict] = []
    releases = 0
    limitations = []
    if http is None or not cik:
        return {"disclosures": [], "releases_retrieved": 0, "limitations": ["guidance acquisition skipped: no http client or CIK"]}
    try:
        sec = SecEdgarClient(http)
        submissions, _ = sec.fetch_submissions(cik)
        snapshot = SecCompanySnapshot({"cik": cik, "submissions": submissions})
        cutoff = datetime.fromisoformat(str(as_of)[:10]).replace(tzinfo=UTC)
        candidates = []
        for filing in snapshot.filings:
            if filing.form not in ("8-K", "6-K"):
                continue
            # Item 2.02 = results of operations (earnings release, Exhibit 99.1).
            if filing.form == "8-K" and "2.02" not in str(filing.items or ""):
                continue
            if filing.accepted_at > cutoff:
                continue
            candidates.append(filing)
        candidates.sort(key=lambda f: f.accepted_at)
        # keep the most recent releases for the given cutoff.
        for filing in candidates[-max_releases:]:
            published = filing.filing_date.isoformat()
            text_parts = []
            for document in _release_documents(sec, cik, filing):
                try:
                    body, _resp = sec.fetch_filing_document(cik, filing.accession, document)
                except Exception:  # pylint: disable=broad-except
                    continue
                text_parts.append(_html_to_text(body.decode("utf-8", "ignore")))
            if not text_parts:
                continue
            combined = "\n".join(text_parts)
            try:
                records = extract_earnings_guidance(
                    combined,
                    published=published,
                    source_url=filing.source_url,
                    evidence_id=f"EARN_{filing.accession}",
                )
            except Exception as exc:  # pylint: disable=broad-except
                limitations.append(f"guidance parse error in {filing.accession}: {type(exc).__name__}: {exc}")
                continue
            if records:
                disclosures.extend(records)
                releases += 1
    except Exception as exc:  # pylint: disable=broad-except
        limitations.append(f"guidance acquisition error: {type(exc).__name__}")
    if not disclosures:
        limitations.append("no explicit quantitative guidance parsed from acquired earnings releases")
    return {"disclosures": disclosures, "releases_retrieved": releases, "limitations": limitations}


def _release_documents(sec, cik, filing) -> list[str]:
    """Return exhibit documents (99.x) of an earnings 8-K/6-K, else its primary document."""
    import re as _re  # pylint: disable=import-outside-toplevel

    accession = filing.accession.replace("-", "")
    index_url = f"https://www.sec.gov/Archives/edgar/data/{int(str(cik))}/{accession}/index.json"
    docs = []
    try:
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
    return docs[:3]


def build_ledger_from_cik(cik, *, http, as_of: str, metrics_series: dict, currency: str | None = None, include_quarters: bool = True) -> dict:
    """Acquire earnings-release guidance and build the ledger input (commitments + limitations)."""
    acq = acquire_guidance_disclosures(cik, http=http, as_of=as_of)
    series = metrics_series
    limitations = list(acq["limitations"])
    if include_quarters:
        q = acquire_quarterly_series(cik, http=http, as_of=as_of)
        series = enrich_metrics_series_with_quarters(metrics_series, q["quarterly"])
        limitations.extend(q["limitations"])
    commitments = extract_commitments(acq["disclosures"], metrics_series=series, as_of=str(as_of)[:10], currency=currency)
    return {
        "commitments": commitments,
        "sources": sorted({d.get("source_url") for d in acq["disclosures"] if d.get("source_url")}),
        "releases_retrieved": acq["releases_retrieved"],
        "limitations": limitations,
        "as_of": str(as_of),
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
    from invest.data.sec import SecEdgarClient

    if http is None or not cik:
        return {"quarterly": {}, "limitations": ["quarterly actuals unavailable: no http/CIK"]}
    try:
        sec = SecEdgarClient(http)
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
        existing = {p[0] for p in merged[metric]}
        for period_end, value in points:
            if period_end not in existing:
                merged[metric].append((period_end, value, "quarter"))
    # quarterly operating margin for margin commitments
    op_q = dict(quarterly.get("operating_income") or [])
    if op_q and rev_q:
        merged.setdefault("operating_margin", [])
        existing = {p[0] for p in merged["operating_margin"]}
        for period_end, op_income in op_q.items():
            revenue = rev_q.get(period_end)
            if revenue and period_end not in existing:
                merged["operating_margin"].append((period_end, op_income / revenue, "quarter"))
    for metric in merged:
        merged[metric].sort(key=lambda p: str(p[0]))
    return merged
