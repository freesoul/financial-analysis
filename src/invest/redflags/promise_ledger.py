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
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, too-many-boolean-expressions, invalid-name, redefined-outer-name, chained-comparison, unused-argument, line-too-long

from __future__ import annotations

import re

# Guidance phrases -> (metric key, period kind). Metric keys are the canonical context keys
# used by the presentation layer; ledger metrics are named per the ledger contract
# (revenue_growth, operating_margin, capex, revenue, eps, fcf, margin).
GUIDANCE_CUES = {
    "revenue_growth": (r"revenue(?:\s+growth)?", "growth"),
    "operating_margin": (r"operating\s+margin", "level"),
    "gross_margin": (r"gross\s+margin", "level"),
    "capex": (r"(?:capital\s+expenditures?|capex)", "absolute"),
    "revenue": (r"(?:net\s+sales|revenue|total\s+revenue)", "absolute"),
    "fcf": (r"(?:free\s+cash\s+flow|fcf)", "absolute"),
    "eps": (r"(?:earnings\s+per\s+share|eps)", "absolute"),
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
_SINGLE_PCT_RE = re.compile(r"(?:of|about|approximately|around|~|at least)\s*(-?\d+(?:\.\d+)?)\s*(?:%|percent)", re.IGNORECASE)
_ABS_RE = re.compile(r"\$?\s*(-?\d+(?:\.\d+)?)\s*(billion|million|bn|mn|b|m)\b", re.IGNORECASE)
_ABS_RANGE_RE = re.compile(
    r"(?:between|from)\s*\$?\s*(-?\d+(?:\.\d+)?)\s*(billion|million|bn|mn|b|m)?\s*(?:and|to)\s*\$?\s*(-?\d+(?:\.\d+)?)\s*(billion|million|bn|mn|b|m)\b",
    re.IGNORECASE,
)
_BILLION_CUR = re.compile(r"(?:revenue|net sales|sales|total revenue|capex|capital expenditures|free cash flow)", re.IGNORECASE)
# A forward-looking setting keeps the same period basis for the following figures.
_PERIOD_SETTING_RE = re.compile(r"(?:guidance|outlook)\s+(?:for|is)\s+(?:its|the)?\s*(fiscal\s+)?(first|second|third|fourth|[0-9]{4})?[^:]{0,40}?:", re.IGNORECASE)


def _normalise_metric(text: str) -> str | None:
    """Map a sentence to a ledger metric.

    Order matters: revenue *growth* guidance must not be mistaken for absolute revenue (and vice
    versa), and margin/growth metrics are percentages whereas revenue/capex/fcf are currency.
    """
    label = str(text or "").lower()
    if re.search(r"revenue\s+growth|sales\s+growth|(?:top|revenue)[- ]line\s+growth", label):
        return "revenue_growth"
    if re.search(r"operating\s+margin", label):
        return "operating_margin"
    if re.search(r"gross\s+margin", label):
        return "gross_margin"
    if re.search(r"earnings\s+per\s+share|\beps\b", label):
        return "eps"
    if re.search(r"free\s+cash\s+flow|\bfcf\b", label):
        return "fcf"
    if re.search(r"capital\s+expenditures?|\bcapex\b", label):
        return "capex"
    if re.search(r"\brevenue\b|net\s+sales|total\s+revenue", label):
        return "revenue"
    return None


def _period_from_text(text: str) -> str | None:
    match = re.search(r"f[is]?y\s?(\d{2,4})\b", text, re.IGNORECASE)
    if match:
        raw = match.group(1)
        year = int(raw) if len(raw) == 4 else 2000 + int(raw)
        return f"FY{year}"
    match = re.search(r"full[- ]year\s+(?:of\s+)?(?:fiscal\s+)?(20\d{2})\b", text, re.IGNORECASE)
    if match:
        return f"FY{match.group(1)}"
    for quarter in ("Q1", "Q2", "Q3", "Q4"):
        match = re.search(rf"\b{quarter}\s+(20\d{{2}})\b", text, re.IGNORECASE)
        if match:
            return f"{quarter.upper()}{match.group(1)}"
    return None


_PCT_METRICS = frozenset({"revenue_growth", "operating_margin", "gross_margin"})


def _parse_range(text: str, metric: str | None = None) -> tuple[float | None, float | None, str | None]:
    """Return (low, high, unit) for a growth (%) or level (%) or absolute guidance.

    ``metric`` disambiguates percentage metrics (growth/margin -> fractions) from currency
    metrics (revenue/capex/fcf -> billions). Without a metric the sentence context decides.
    """
    pct_metric = metric in _PCT_METRICS if metric else False
    currency_metric = metric in {"revenue", "capex", "fcf"} if metric else False
    dollar_context = bool(_BILLION_CUR.search(text))
    abs_range = _ABS_RANGE_RE.search(text)
    if abs_range and not pct_metric and (currency_metric or dollar_context):
        low_raw, unit_a, high_raw, unit_b = abs_range.groups()
        # Scale each endpoint by its OWN unit; inherit the other endpoint's unit only when one
        # is omitted ("between $900 million and $1 billion" -> 0.9 and 1.0, not 0.001 and 0.9).
        low_unit = (unit_a or unit_b or "b").lower()
        high_unit = (unit_b or unit_a or "b").lower()
        low_scale = 1.0 if low_unit in ("billion", "bn", "b") else 0.001
        high_scale = 1.0 if high_unit in ("billion", "bn", "b") else 0.001
        low, high = float(low_raw) * low_scale, float(high_raw) * high_scale
        return min(low, high), max(low, high), "bn"
    pct_range = _RANGE_RE.search(text)
    if pct_range:
        low, high = float(pct_range.group(1)) / 100.0, float(pct_range.group(2)) / 100.0
        return min(low, high), max(low, high), "pct"
    if abs_range:
        low_raw, _unit_a, high_raw, _unit_b = abs_range.groups()
        try:
            low, high = float(low_raw) / 100.0, float(high_raw) / 100.0
        except (TypeError, ValueError):
            return (None, None, None)
        return min(low, high), max(low, high), "pct"
    single = _SINGLE_PCT_RE.search(text)
    if single:
        value = float(single.group(1)) / 100.0
        return value, value, "pct"
    if not pct_metric:
        abs_single = _ABS_RE.search(text)
        if abs_single:
            value = float(abs_single.group(1))
            unit = abs_single.group(2).lower()
            scale = 1.0 if unit in ("billion", "bn", "b") else 0.001  # convert to billions
            return value * scale, value * scale, "bn"
    return None, None, None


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


_METRIC_LABELS = "revenue|net sales|total revenue|gross margin|operating margin|operating expenses|earnings per share|eps|free cash flow|fcf|capital expenditures|capex"
_METRIC_LABEL_RE = re.compile(rf"(?=\b(?:{_METRIC_LABELS})\b(?:\s+between|\s+of|\s+growth|\s*$|\s+in))", re.IGNORECASE)


def _split_guidance_blocks(chunks: list[str]) -> list[str]:
    """Split a one-line guidance block ('... quarter: revenue between X and Y gross margin between A and B ...')
    into per-figure fragments so each figure is parsed with the correct metric and period."""
    out = []
    for chunk in chunks:
        if len(chunk) < 60 or (" between " not in chunk.lower() and "guidance" not in chunk.lower()):
            out.append(chunk)
            continue
        # Drop a leading 'guidance/outlook for ... quarter:' opener so the first figure parses cleanly.
        block = re.sub(r"^.*?(guidance|outlook)[^:]{0,120}:\s*", "", chunk, count=1, flags=re.IGNORECASE)
        parts = [p.strip() for p in _METRIC_LABEL_RE.split(block) if p.strip()]
        # Only split when it is genuinely a multi-figure block (>=2 distinct figure starts),
        # never a normal sentence that merely mentions a metric mid-way.
        # Keep only fragments that begin with a figure label; trailing narrative is dropped.
        figure_parts = [part for part in parts if _normalise_metric(part)]
        if len(figure_parts) >= 2:
            out.extend(figure_parts)
        else:
            out.append(chunk)
    return out


def extract_commitments(disclosures: list[dict], *, metrics_series: dict | None = None, as_of: str, currency: str | None = None) -> list[dict]:
    """Extract point-in-time quantitative commitments from disclosure records.

    ``disclosures`` items: ``{"text", "published", "source_url", "evidence_id",
    "locator", "kind"}``. Returns ledger input dicts (see :mod:`ledger`) with ``published``
    strictly <= ``as_of`` and reconciled ``actual`` from ``metrics_series`` where comparable.
    """
    metrics_series = metrics_series or {}
    commitments: dict[tuple[str, str], dict] = {}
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
        for sentence in sentence_iter:
            # A new "guidance for ... quarter/year" opener updates the period for following figures.
            opener = _guidance_setting_period(sentence)
            if opener:
                block_period = opener
            metric = _normalise_metric(sentence)
            if metric is None:
                continue
            if _is_result_statement(sentence):
                continue
            if not (_looks_like_guidance(sentence) or guidance_present):
                continue
            period = _period_from_text(sentence) or block_period
            if period is None:
                continue
            key = (metric, period)
            low, high, unit = _parse_range(sentence, metric)
            if unit == "bn" and low is not None:
                # Normalise absolute ($bn) guidance to millions, matching the metric series units.
                low, high, unit = low * 1000.0, high * 1000.0, "m"
            if low is None:
                # A same-metric/period disclosure without a number can still abandon, revise or
                # explain an existing commitment (e.g. "we no longer provide ... guidance").
                _apply_qualitative_update(commitments.get(key), sentence, published)
                continue
            if key not in commitments:
                commitments[key] = {
                    "commitment_id": f"{metric}:{period}",
                    "metric": metric,
                    "period": period,
                    "basis": "yoy" if metric == "revenue_growth" else "reported",
                    "currency": currency,
                    "representative": "management",
                    "published": published,
                    "original": {"low": low, "high": high, "definition": metric, "unit": unit, "deadline": None},
                    "revisions": [],
                    "actual": None,
                    "actual_period": period,
                    "actual_definition": metric,
                    "external_shock": False,
                    "explanation": None,
                    "abandoned": False,
                    "deadline_met": None,
                    "evidence": [{"evidence_id": record.get("evidence_id"), "source_url": record.get("source_url"), "quote": sentence.strip()[:280], "published_at": published}],
                    "_source_published": published,
                }
                if any(cue in sentence.lower() for cue in _SHOCK_CUES):
                    commitments[key]["external_shock"] = True
            else:
                commitment = commitments[key]
                if published < commitment["_source_published"]:
                    continue
                revision = {"date": published, "low": low, "high": high}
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

    result = []
    cutoff = str(as_of)[:10]
    for commitment in commitments.values():
        commitment.pop("_source_published", None)
        _reconcile_actual(commitment, metrics_series, cutoff=cutoff)
        result.append(commitment)
    result.sort(key=lambda c: (c["period"], c["metric"]))
    return result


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
    """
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


_ORDINAL = {"first": 1, "second": 2, "third": 3, "fourth": 4}
_SETTING_RE = re.compile(
    r"(?:guidance|outlook)\s+(?:for|is)?\s*(?:its|the)?\s*(?:(fiscal)\s+)?(first|second|third|fourth|20\d{2})\s*(?:quarter|fiscal\s+quarter)?",
    re.IGNORECASE,
)


_QUARTER_ORDINAL = {"first": 1, "second": 2, "third": 3, "fourth": 4}


def _guidance_setting_period(text: str) -> str | None:
    """Extract 'guidance for its fiscal 2016 second quarter' -> 'Q22016' or 'FY2024'."""
    lower = text.lower()
    # e.g. "guidance for its fiscal 2016 second quarter"
    flat = re.sub(r"\s+", " ", lower)
    q = re.search(r"guidance\s+for\s+(?:the\s+)?(?:its\s+)?(?:fiscal\s+)?(20\d{2})\s+(first|second|third|fourth)\s+quarter", flat)
    if q:
        return f"Q{_QUARTER_ORDINAL[q.group(2)]}{q.group(1)}"
    q2 = re.search(r"guidance\s+for\s+(?:the\s+)?(first|second|third|fourth)\s+quarter\s+of\s+(?:fiscal\s+)?(20\d{2})", flat)
    if q2:
        return f"Q{_QUARTER_ORDINAL[q2.group(1)]}{q2.group(2)}"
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
    if metric in ("capex", "revenue", "fcf"):
        mapping = {"capex": "capex", "revenue": "revenue"}
        if metric == "fcf":
            ocf = _year_value("operating_cash_flow", year)
            capex = _year_value("capex", year)
            return (ocf - capex) if ocf is not None and capex is not None else None
        value = _year_value(mapping[metric], year)
        return value
    return None


def disclosures_from_records(records: list[dict]) -> list[dict]:
    """Adapt generic evidence records (``url``/``text``/``published_at``...) to disclosures."""
    out = []
    for record in records or []:
        text = record.get("text") or record.get("quote") or ""
        if not text:
            continue
        published = record.get("published_at") or record.get("filed") or record.get("available_at")
        out.append(
            {
                "text": text,
                "published": str(published)[:10] if published else None,
                "source_url": record.get("url") or record.get("source_url"),
                "evidence_id": record.get("evidence_id"),
                "locator": record.get("locator"),
                "kind": record.get("kind"),
            }
        )
    return out


def build_ledger_inputs(analysis: dict, *, as_of: str, disclosures: list[dict] | None = None) -> dict:
    """Build ``{"commitments", "sources", "limitations"}`` for a payload's ``guidance`` block.

    ``analysis`` is a unified ``analyze_ticker`` result (or the normalized payload). Disclosures
    default to filing/press excerpts found in ``analysis["evidence"]``; a caller may pass extra
    ``disclosures``. Point-in-time: only records published on/before ``as_of`` are used.
    """
    evidence = analysis.get("evidence") or []
    records = disclosures_from_records(evidence) if disclosures is None else disclosures
    metrics_series, currency = _metrics_series_from_analysis(analysis)
    commitments = extract_commitments(records, metrics_series=metrics_series, as_of=str(as_of)[:10], currency=currency)
    sources = sorted({(c.get("evidence") or [{}])[0].get("source_url") for c in commitments if (c.get("evidence") or [{}])[0].get("source_url")})
    limitations = []
    if not commitments:
        limitations.append("no explicit quantitative guidance parsed from available disclosures")
    return {"commitments": commitments, "sources": sources, "limitations": limitations, "as_of": str(as_of)}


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

_EARNINGS_CUES = ("expect", "outlook", "guidance", "anticipate", "full-year", "full year", "we project", "we believe")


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
        if not any(cue in low for cue in _EARNINGS_CUES):
            continue
        if not (_RANGE_RE.search(sentence) or _SINGLE_PCT_RE.search(sentence) or _ABS_RE.search(sentence)):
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
