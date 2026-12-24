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
_REVISION_CUES = ("raise", "raises", "raised", "lower", "lowers", "lowered", "cut", "cuts", "increased guidance", "reduced guidance", "update", "narrow", "narrowed")
_SHOCK_CUES = ("supply", "tariff", "pandemic", "chip shortage", "recession", "macro", "inflation", "shortage", "geopolitical", "export control", "sanction", "currency", "foreign exchange", "fx")
_ABANDON_CUES = ("no longer", "withdraw", "abandon", "discontinue guidance")
_RANGE_RE = re.compile(r"(-?\d+(?:\.\d+)?)\s*(?:%|percent)\s*(?:to|-|\u2013|and)\s*(-?\d+(?:\.\d+)?)\s*(?:%|percent)", re.IGNORECASE)
_SINGLE_PCT_RE = re.compile(r"(?:of|about|approximately|around|~|at least)\s*(-?\d+(?:\.\d+)?)\s*(?:%|percent)", re.IGNORECASE)
_ABS_RE = re.compile(r"\$?\s*(-?\d+(?:\.\d+)?)\s*(billion|million|bn|mn|b|m)\b", re.IGNORECASE)


def _normalise_metric(text: str) -> str | None:
    label = str(text or "")
    for metric, (pattern, _kind) in GUIDANCE_CUES.items():
        token = re.split(r"(?:\bof\b|\bto\b|\bfrom\b)", label, maxsplit=1, flags=re.IGNORECASE)[0]
        if re.search(rf"\b{pattern}\b", token, re.IGNORECASE):
            return metric
    return None


def _period_from_text(text: str) -> str | None:
    match = re.search(r"f[is]?y\s?(\d{2,4})", text, re.IGNORECASE)
    if match:
        raw = match.group(1)
        year = int(raw) if len(raw) == 4 else 2000 + int(raw)
        return f"FY{year}"
    match = re.search(r"\b(20\d{2})\b", text)
    if match:
        return f"FY{match.group(1)}"
    for quarter in ("Q1", "Q2", "Q3", "Q4"):
        match = re.search(rf"\b{quarter}\s+(20\d{{2}})\b", text, re.IGNORECASE)
        if match:
            return f"{quarter.upper()}{match.group(1)}"
    return None


def _parse_range(text: str) -> tuple[float | None, float | None, str | None]:
    """Return (low, high, unit) for a growth (%) or level (%) or absolute guidance."""
    match = _RANGE_RE.search(text)
    if match:
        low, high = float(match.group(1)) / 100.0, float(match.group(2)) / 100.0
        return min(low, high), max(low, high), "pct"
    match = _SINGLE_PCT_RE.search(text)
    if match:
        value = float(match.group(1)) / 100.0
        return value, value, "pct"
    match = _ABS_RE.search(text)
    if match:
        value = float(match.group(1))
        unit = match.group(2).lower()
        scale = 1.0 if unit in ("billion", "bn", "b") else 0.001  # convert to billions
        return value * scale, value * scale, "bn"
    return None, None, None


def _looks_like_guidance(text: str) -> bool:
    low = text.lower()
    return any(cue in low for cue in _FUTURE_CUES)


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
        sentence_iter = re.split(r"(?<=;)\s+|(?<=[.!?])\s+(?=[A-Z])", text)
        for sentence in sentence_iter:
            metric = _normalise_metric(sentence)
            if metric is None or not _looks_like_guidance(sentence):
                continue
            period = _period_from_text(sentence)
            if period is None:
                continue
            key = (metric, period)
            low, high, unit = _parse_range(sentence)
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


def _period_after_cutoff(period: str, cutoff: str) -> bool:
    """True when the forecast period's end (as observable date) is after the cutoff."""
    if not cutoff:
        return False
    if period.startswith("FY"):
        year = period[2:]
        return f"{year}-12-31" > cutoff
    match = re.match(r"Q([1-4])(\d{4})", period)
    if match:
        month = str(int(match.group(1)) * 3).zfill(2)
        last_day = {3: "31", 6: "30", 9: "30", 12: "31"}[int(month)]
        return f"{match.group(2)}-{month}-{last_day}" > cutoff
    return False


def _series_value_for_period(series: list, period: str):
    for row in series:
        if not isinstance(row, (list, tuple)) or len(row) < 2:
            continue
        period_end, value = row[0], row[1]
        if value is None:
            continue
        if _period_matches(period_end, period):
            return float(value)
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
    """Derive growth/level metrics for FY periods from the canonical annual series."""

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
