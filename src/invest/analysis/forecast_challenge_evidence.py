"""One targeted primary-disclosure evidence check for a credible forecast challenge.

Section 3.3 of ``docs/ai_optimization.md``: instead of another reviewer, spend at most
one AI step asking for the single disclosure that could resolve the highest-impact
credible unresolved forecast challenge, acquire it through one bounded primary
issuer-filing route, and verify it deterministically.

Trust boundaries (all enforced in code, never by the AI payload):

* Exactly one ``chat_json`` call, and only for the single highest-impact eligible
  challenge. The AI may only pick a ``template_id`` from the deterministic allowlist
  for the identified challenge type and phrase a two-sided test. It may not supply
  URLs, source routes, filing forms or query terms; any URL in the payload fails
  closed before acquisition.
* Acquisition is at most one call to the caller-supplied ``acquire_filing`` callable
  with a deterministic descriptor mirroring the existing ``sec_filing_search``
  research requests (see :mod:`invest.analysis.evidence`). The descriptor carries
  no URL: the adapter (owned by the orchestrator) resolves it through the existing
  primary issuer-filing routes.
* Scope is deliberately narrowed to the supported reinvestment case
  (``capex_pct_revenue``): every other challenge type is unsupported/manual-review
  and the speculative margin/growth/working-capital/tax templates are deleted.
  Evidence is decisive only when it is a truly new quote (normalized sentence absent
  from supplied evidence — a new id alone is insufficient), subject-owned, dated at
  or before ``as_of``, primary-source kind, and an explicit issuer-forward,
  unhedged, uncontested observation binding metric → single percentage → revenue
  denominator for one explicit period matched to a specific consumed forecast-year
  assumption value (never a horizon mean, never a historical-revenue denominator,
  never a money amount rescaled by historical revenue). Historical, period-absent,
  multi-year, adjusted-basis, hedged, third-party, maintenance/net-basis, or
  unrelated-number sentences carry named falsifiers (see
  ``DECISIVE_FALSIFIERS``) and remain merely corroborative. The comparison is
  deterministic with a grey zone: values between the support and contradiction
  tolerances are inconclusive, not decisive.
* This helper never overwrites a forecast and never clears a challenge itself. It
  returns verified evidence plus a deterministic disposition; the orchestrator may
  revalidate (``validate_adversarial_review``) at most once, and only when
  ``revalidate_once`` is true (new decisive evidence). Missing, mixed or merely
  corroborative evidence leaves the manual-review flag exactly as validated.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import Any

from ..company.ai import OpenAIClient
from ..data.http import OfflineViolation
from .economic_validation import _sentence_supports_metric, validate_adversarial_review

ROLE = "forecast_challenge_evidence"
SCHEMA = "forecast_challenge_evidence_v1"

FORECAST_CHALLENGE_EVIDENCE_SYSTEM_PROMPT = (
    "You are a bounded evidence planner for one unresolved forecast challenge. "
    "Choose exactly one template_id from the allowed list supplied by the caller; "
    "the caller alone deterministically derives filing forms, query terms and the "
    "quantitative pass/fail thresholds. Never invent URLs, source routes, forms or "
    "query terms. State a genuinely two-sided test: the single primary disclosure "
    "that would support the forecast and the same disclosure contradicting it. "
    "Missing, historical-only or merely corroborative disclosure must be described "
    "as inconclusive, never as decisive. Return only JSON matching the supplied schema."
)

_SEVERITY_RANK = {"low": 0, "medium": 1, "high": 2}
_PRIMARY_KIND_MARKERS = ("filing", "sec", "esef", "earnings_release", "annual_report", "company_fact", "inline_xbrl")
_DISCOVERY_KINDS = {"news_headline", "peer_financial_metric", "market_profile_observation", "discovery"}
_URL_RE = re.compile(r"https?://", re.IGNORECASE)
# Lookahead, not \b, after the unit: a trailing % before whitespace has no word boundary.
_PCT_RE = re.compile(r"(-?\d+(?:\.\d+)?)\s*(?:%|percent)(?![A-Za-z0-9])", re.IGNORECASE)
_DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")

# Conditions that falsify decisiveness (each forces corroborative/manual-review).
# Kept as data so the returned audit/two-sided test can name them deterministically.
DECISIVE_FALSIFIERS: tuple[str, ...] = (
    "quote_not_new_existing_evidence",
    "historical_not_forward",
    "hedged_or_conditional",
    "third_party_attribution",
    "negated_disclosure",
    "metric_not_bound_to_percentage",
    "unrelated_number_in_sentence",
    "denominator_not_revenue_of_same_period",
    "adjusted_or_noncomparable_basis",
    "net_or_maintenance_capex_subset_scope",
    "period_absent",
    "period_is_base_or_past_year",
    "period_not_a_consumed_forecast_year",
    "multi_year_or_range_scope",
    "multiple_periods_in_sentence",
    "contested_duplicate_value_for_same_year",
)

# Explicit issuer-forward language. Historical reporting ("was", "were") with an
# explicit past/base-year period is falsified by period matching below, not by
# tense alone; hedged modals are falsified separately.
_FORWARD_RE = re.compile(
    r"\b(expects?|expected|expecting|anticipat\w+|guidance|outlook|forecasts?\b|forecasted|plans?\s+to|planned|will\s+(?:spend|invest)|target(?:s|ed)?\s+(?:capex|capital))",
    re.IGNORECASE,
)
_HEDGED_RE = re.compile(r"\b(may|might|could|possibly|potentially)\b", re.IGNORECASE)
_THIRD_PARTY_RE = re.compile(r"\b(analysts?|consensus|industry\s+(?:expects?|forecast)|market\s+expects?|third[-\s]party|consultants?)\b", re.IGNORECASE)
_BASIS_FALSIFIER_RE = re.compile(
    r"\b(adjusted|non[-\s]?gaap|constant\s+currency|pro[-\s]?forma|underlying)\b",
    re.IGNORECASE,
)
_SCOPE_FALSIFIER_RE = re.compile(r"\b(net|maintenance)\b[^.]{0,30}\b(capex|capital\s+expenditure)", re.IGNORECASE)
# Bound patterns: metric phrase and the single % with no other digit between them,
# and the % immediately tied to the revenue denominator.
_BOUND_FORWARD_RE = re.compile(
    r"\b(?:capex|capital\s+expenditures?|purchases\s+of\s+property\s+and\s+equipment)\b[^0-9%]{0,50}?"
    r"(-?\d+(?:\.\d+)?)\s*(?:%|percent)(?![A-Za-z0-9])\s+of\s+(net\s+sales|sales|revenue)\b",
    re.IGNORECASE,
)
_BOUND_REVERSE_RE = re.compile(
    r"(-?\d+(?:\.\d+)?)\s*(?:%|percent)(?![A-Za-z0-9])\s+of\s+(net\s+sales|sales|revenue)\b[^0-9%]{0,50}?"
    r"\b(?:capex|capital\s+expenditures?|purchases\s+of\s+property\s+and\s+equipment)\b",
    re.IGNORECASE,
)
_MULTI_YEAR_RE = re.compile(
    r"\b(over\s+the\s+(?:next|coming)\s+\w+\s+years?|over\s+(?:three|five|two|four|\d+)\s+years?|"
    r"(?:19|20)\d{2}\s*(?:-|\u2013|\u2014|to|through)\s*(?:19|20)\d{2}|fiscal\s+years?\s+(?:19|20)\d{2}\s*(?:-|to|through)|"
    r"annually\s+through|through\s+(?:19|20)\d{2})\b",
    re.IGNORECASE,
)
_FY_RE = re.compile(r"\bfy\s?(\d{4}|\d{2})\b", re.IGNORECASE)
_MONTH_RE = r"(?:january|february|march|april|may|june|july|august|september|october|november|december)"

# Single supported template: issuer-forward capex as % of revenue for one specific
# forecast fiscal year. All other challenge types are unsupported (manual review);
# the former margin/growth/working-capital/tax templates were speculative breadth
# and have been deleted rather than generalized.
_TEMPLATES: dict[str, dict[str, Any]] = {
    "reinvestment_capex": {
        "template_ids": ("forward_capex_percent_of_revenue",),
        "metrics": ("capex_pct_revenue",),
        "forms": ("10-K", "20-F", "10-Q", "8-K", "6-K"),
        "query_terms": (
            "capex guidance",
            "capital expenditure outlook",
            "capital expenditure expects",
            "capex percent of revenue",
            "purchases of property and equipment",
        ),
        "keywords": (
            "capex",
            "capital expenditure",
            "capital expenditures",
            "purchases of property",
            "investment in property",
            "property and equipment",
        ),
        "disclosure_type": "issuer forward capex_pct_revenue guidance (% of revenue) for one specific forecast fiscal year",
    },
}

_REINVESTMENT_TEXT_MARKERS = (
    "capex",
    "capital expenditure",
    "capital expenditures",
    "reinvestment",
    "capitalized development",
    "capitalised development",
    "purchases of property",
)


def _as_date(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    match = _DATE_RE.search(text)
    if match:
        return match.group(1)
    return None


def _norm(value: Any) -> str:
    return str(value or "").strip().lower()


def _norm_cik(value: Any) -> str:
    text = re.sub(r"\D", "", str(value or ""))
    return str(int(text)) if text else ""


def _challenge_rows(
    adversarial_validation: Mapping[str, Any],
    *,
    evidence: Sequence[Mapping[str, Any]],
    assumptions: Sequence[Mapping[str, Any]],
    profile: Mapping[str, Any],
) -> list[dict]:
    """Validated challenge rows, computing the deterministic validation once for raw input."""
    if not isinstance(adversarial_validation, Mapping):
        return []
    rows = adversarial_validation.get("challenges")
    if isinstance(rows, list):
        return [row for row in rows if isinstance(row, dict)]
    nested = adversarial_validation.get("validation")
    if isinstance(nested, Mapping) and isinstance(nested.get("challenges"), list):
        return [row for row in nested["challenges"] if isinstance(row, dict)]
    if isinstance(adversarial_validation.get("material_challenges"), list):
        validated = validate_adversarial_review(
            dict(adversarial_validation),
            evidence_by_id={str(r["evidence_id"]): dict(r) for r in evidence if isinstance(r, Mapping) and r.get("evidence_id")},
            assumptions=list(assumptions) if assumptions else None,
            actuals=profile.get("actuals") if isinstance(profile, Mapping) else None,
        )
        return [row for row in validated.get("challenges", []) if isinstance(row, dict)]
    return []


def _row_priority(row: Mapping[str, Any]) -> tuple[int, ...]:
    quantified = row.get("quantified_impact") if isinstance(row.get("quantified_impact"), Mapping) else {}
    return (
        1 if row.get("blocking") else 0,
        1 if row.get("credible_unresolved") else 0,
        _SEVERITY_RANK.get(_norm(row.get("effective_severity")) or "low", 0),
        int(quantified.get("context_corroborated_tokens") or 0) if isinstance(quantified, Mapping) else 0,
        int(quantified.get("numeric_token_count") or 0) if isinstance(quantified, Mapping) else 0,
        len(row.get("evidence_ids_valid") or []) if isinstance(row.get("evidence_ids_valid"), list) else 0,
        -int(row.get("challenge_index") or 0),
    )


def select_highest_impact_credible_challenge(rows: Sequence[Mapping[str, Any]]) -> dict | None:
    """Single highest-impact credible unresolved (validated, manual-review) challenge.

    Blocking highs outrank credible-unresolved rows, then effective severity, then
    quantified corroboration. Resolved, duplicate, unsupported and not-yet-validated
    rows are never eligible; ties keep the earliest challenge.
    """
    eligible = [
        row
        for row in rows
        if isinstance(row, Mapping)
        and row.get("status") == "validated_material"
        and (row.get("credible_unresolved") or row.get("blocking") or row.get("manual_review_required"))
    ]
    if not eligible:
        return None
    return dict(max(eligible, key=_row_priority))


def _assumption_map(assumptions: Sequence[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    out: dict[str, Mapping[str, Any]] = {}
    for row in assumptions or []:
        if isinstance(row, Mapping) and row.get("metric"):
            out[str(row["metric"])] = row
    return out


def _forecast_values(row: Mapping[str, Any] | None) -> list[float]:
    """Consumed per-year assumption values in order (index 0 = first forecast year)."""
    if not isinstance(row, Mapping):
        return []
    values: list[float] = []
    for value in row.get("values") or []:
        if isinstance(value, bool):
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(number):
            values.append(number)
    return values


def _year_of(value: Any) -> int | None:
    text = str(value or "").strip()
    if not text:
        return None
    if text.isdigit() and len(text) == 4:
        return int(text)
    parsed = _as_date(text)
    if parsed:
        return int(parsed[:4])
    fy = _FY_RE.search(text)
    if fy:
        raw = fy.group(1)
        return int(raw) if len(raw) == 4 else 2000 + int(raw)
    year = re.search(r"\b((?:19|20)\d{2})\b", text)
    return int(year.group(1)) if year else None


def _base_period_year(
    profile: Mapping[str, Any],
    subject: Mapping[str, Any],
    evidence: Sequence[Mapping[str, Any]],
) -> tuple[int | None, str | None]:
    """Latest actual fiscal year the forecast values follow, with its source.

    Priority: explicit assumption years are handled by the caller; here profile
    actuals/annual_filing, then subject, then the latest subject-owned existing
    evidence period. An unknown base year means no period can be matched, so no
    observation can be decisive.
    """
    actuals = profile.get("actuals") if isinstance(profile.get("actuals"), Mapping) else {}
    annual = profile.get("annual_filing") if isinstance(profile.get("annual_filing"), Mapping) else {}
    candidates: list[tuple[Any, str]] = [
        (actuals.get("period_end"), "profile_actuals_period_end"),
        (actuals.get("report_date"), "profile_actuals_report_date"),
        (actuals.get("_annual_report_date"), "profile_actuals_annual_report_date"),
        (profile.get("actuals_period"), "profile_actuals_period"),
        (profile.get("period_end"), "profile_period_end"),
        (annual.get("report_date"), "profile_annual_filing_report_date"),
        (profile.get("fiscal_year_end"), "profile_fiscal_year_end"),
        (subject.get("fiscal_year_end"), "subject_fiscal_year_end"),
        (subject.get("period_end"), "subject_period_end"),
        (subject.get("actuals_period"), "subject_actuals_period"),
    ]
    for value, source in candidates:
        year = _year_of(value)
        if year is not None:
            return year, source
    subject_ids = _subject_identifiers(subject, profile)
    years = [
        year
        for row in evidence
        if isinstance(row, Mapping)
        and _subject_owned(row, subject_ids)
        and (year := _year_of((row.get("metadata") or {}).get("period_end") if isinstance(row.get("metadata"), Mapping) else None)) is not None
    ]
    if years:
        return max(years), "existing_evidence_latest_period_end"
    return None, None


def _year_values(
    row: Mapping[str, Any] | None,
    *,
    profile: Mapping[str, Any],
    subject: Mapping[str, Any],
    evidence: Sequence[Mapping[str, Any]],
) -> tuple[list[dict], int | None, str | None]:
    """Per-index consumed forecast years: [{index, fiscal_year, value}]."""
    values = _forecast_values(row)
    explicit: list[int] = []
    if isinstance(row, Mapping) and isinstance(row.get("years"), list):
        for item in row["years"]:
            year = _year_of(item)
            if year is None:
                explicit = []
                break
            explicit.append(year)
        if len(explicit) != len(values):
            explicit = []
    if explicit:
        return ([{"index": i, "fiscal_year": y, "value": v} for i, (y, v) in enumerate(zip(explicit, values, strict=True))], explicit[0] - 1, "assumption_row_years")
    base_year, source = _base_period_year(profile, subject, evidence)
    if base_year is None:
        return ([{"index": i, "fiscal_year": None, "value": v} for i, v in enumerate(values)], None, None)
    return ([{"index": i, "fiscal_year": base_year + 1 + i, "value": v} for i, v in enumerate(values)], base_year, source)


def classify_forecast_challenge(
    row: Mapping[str, Any],
    *,
    assumptions: Sequence[Mapping[str, Any]],
) -> tuple[str | None, str | None]:
    """Map a validated challenge to the single supported reinvestment case.

    Supported only when the contested metric is ``capex_pct_revenue``, plus the one
    documented exception: an ``ebit_margin`` challenge whose mechanism explicitly
    depends on lower reinvestment/capex. Every other metric (including margin,
    growth, working capital, tax and D&A challenges) is unsupported/manual-review.
    """
    amap = _assumption_map(assumptions)
    raw = row.get("raw") if isinstance(row.get("raw"), Mapping) else {}
    metric = _norm(row.get("assumption_metric") or row.get("metric") or raw.get("assumption_metric") or raw.get("metric"))
    text = " ".join(
        str(part or "")
        for part in (
            raw.get("challenge"),
            raw.get("mechanism_flaw") or raw.get("economic_mechanism") or raw.get("mechanism"),
            row.get("economic_mechanism"),
            raw.get("suggested_review") or row.get("suggested_review"),
        )
    ).lower()
    if not _forecast_values(amap.get("capex_pct_revenue")):
        return None, None
    if metric == "capex_pct_revenue":
        return "reinvestment_capex", "capex_pct_revenue"
    if metric == "ebit_margin" and any(marker in text for marker in _REINVESTMENT_TEXT_MARKERS):
        return "reinvestment_capex", "capex_pct_revenue"
    return None, None


def _tolerances(forecast_value: float) -> tuple[float, float]:
    """(support, contradiction) tolerances vs one consumed year value; between is grey."""
    return max(0.02, 0.30 * abs(forecast_value)), max(0.04, 0.60 * abs(forecast_value))


def _subject_identifiers(subject: Mapping[str, Any], profile: Mapping[str, Any]) -> dict[str, set[str]]:
    company_ids = {_norm(subject.get("company_id")), _norm(profile.get("company_id"))}
    tickers: set[str] = set()
    for source in (subject, profile):
        for key in ("ticker", "symbol"):
            if source.get(key):
                tickers.add(_norm(source[key]).upper())
        for key in ("tickers", "symbols"):
            values = source.get(key)
            if isinstance(values, list):
                tickers.update(_norm(v).upper() for v in values if _norm(v))
    ciks = {_norm_cik(subject.get("cik")), _norm_cik(profile.get("cik"))}
    names = {_norm(subject.get("name")), _norm(profile.get("name"))}
    return {
        "company_ids": {v for v in company_ids if v},
        "tickers": {v for v in tickers if v},
        "ciks": {v for v in ciks if v},
        "names": {v for v in names if v},
    }


def _record_identifiers(record: Mapping[str, Any]) -> dict[str, set[str]]:
    metadata = record.get("metadata") if isinstance(record.get("metadata"), Mapping) else {}
    company_ids = {_norm(record.get("company_id")), _norm(metadata.get("company_id"))}
    tickers = {_norm(record.get("ticker") or record.get("symbol") or metadata.get("ticker") or metadata.get("symbol")).upper()}
    ciks = {_norm_cik(record.get("cik") or metadata.get("cik")), _norm_cik(record.get("filer_cik"))}
    names = {_norm(record.get("issuer_name") or record.get("entity_name") or record.get("name"))}
    return {
        "company_ids": {v for v in company_ids if v},
        "tickers": {v for v in tickers if v},
        "ciks": {v for v in ciks if v},
        "names": {v for v in names if v},
    }


def _subject_owned(record: Mapping[str, Any], subject_ids: dict[str, set[str]]) -> bool:
    record_ids = _record_identifiers(record)
    if record_ids["company_ids"] & subject_ids["company_ids"]:
        return True
    if record_ids["ciks"] & subject_ids["ciks"]:
        return True
    if record_ids["tickers"] & subject_ids["tickers"] and not (record_ids["company_ids"] - subject_ids["company_ids"]):
        return True
    if record_ids["company_ids"] or record_ids["ciks"]:
        return False  # an explicit different subject identity is a mismatch, never owned
    # No explicit identifier: publisher/issuer text naming the subject is the only route,
    # and only when it names the subject (never a bare ticker substring in prose).
    publisher = _norm(record.get("publisher") or record.get("provider") or "")
    return any(len(name) >= 4 and name in publisher for name in subject_ids["names"])


def _is_primary(record: Mapping[str, Any]) -> bool:
    kind = _norm(record.get("kind"))
    if kind in _DISCOVERY_KINDS:
        return False
    if any(marker in kind for marker in _PRIMARY_KIND_MARKERS):
        return True
    haystack = " ".join(_norm(record.get(key)) for key in ("provider", "publisher", "source_url"))
    return any(marker in haystack for marker in ("sec edgar", "sec.gov", "esef", "issuer filing", "filings.xbrl"))


def _record_date(record: Mapping[str, Any]) -> str | None:
    metadata = record.get("metadata") if isinstance(record.get("metadata"), Mapping) else {}
    for candidate in (
        metadata.get("period_end"),
        record.get("period_end"),
        record.get("report_date"),
        record.get("available_at"),
        record.get("published_at"),
        record.get("filed_at"),
        record.get("filing_date"),
        record.get("date"),
    ):
        parsed = _as_date(candidate)
        if parsed:
            return parsed
    return None


def _future_dated(record: Mapping[str, Any], as_of_date: str) -> bool:
    for key in ("available_at", "published_at", "filed_at", "filing_date", "retrieved_at"):
        parsed = _as_date(record.get(key))
        if parsed and key != "retrieved_at" and parsed > as_of_date:
            return True
    primary = _record_date(record)
    return bool(primary and primary > as_of_date)


def _sentences(record: Mapping[str, Any]) -> list[str]:
    haystack = " ".join(str(record.get(key) or "") for key in ("text", "excerpt", "summary", "body", "content"))
    if not haystack.strip():
        meta = record.get("metadata") if isinstance(record.get("metadata"), Mapping) else {}
        haystack = str(meta.get("text") or "")
    parts = re.split(r"(?<![0-9])\.\s+|;\s*|\n+", haystack)
    return [part.strip() for part in parts if part.strip()]


def _norm_quote(sentence: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", (sentence or "").lower()))


def _existing_quotes(evidence: Sequence[Mapping[str, Any]]) -> set[str]:
    quotes: set[str] = set()
    for record in evidence:
        if isinstance(record, Mapping):
            quotes.update(_norm_quote(sentence) for sentence in _sentences(record) if _norm_quote(sentence))
    return quotes


def _sentence_period(
    sentence: str,
    *,
    year_values: Sequence[Mapping[str, Any]],
    base_year: int | None,
) -> tuple[int | None, int | None, float | None, list[str]]:
    """(fiscal_year, forecast_index, specific_consumed_value, falsifiers) for one sentence."""
    low = sentence.lower()
    if _MULTI_YEAR_RE.search(low):
        return None, None, None, ["multi_year_or_range_scope"]
    years: set[int] = set()
    for match in _FY_RE.finditer(low):
        raw = match.group(1)
        years.add(int(raw) if len(raw) == 4 else 2000 + int(raw))
    years.update(int(m.group(1)) for m in re.finditer(r"\bfiscal\s+(?:year\s+)?((?:19|20)\d{2})\b", low))
    years.update(int(m.group(1)) for m in re.finditer(r"\b((?:19|20)\d{2})\s+fiscal\b", low))
    years.update(int(m.group(1)) for m in re.finditer(r"\b(?:in|for|during|ending|by)\s+((?:19|20)\d{2})\b", low))
    years.update(int(m.group(1)) for m in re.finditer(rf"\bending\s+{_MONTH_RE}\s+\d{{1,2}},?\s+((?:19|20)\d{{2}})\b", low))
    years.update(int(m.group(1)) for m in re.finditer(r"\b((?:19|20)\d{2})-\d{2}-\d{2}\b", low))
    falsifiers: list[str] = []
    if not years and re.search(r"\b(next|coming)\s+(?:fiscal\s+)?year\b", low):
        first_year = year_values[0].get("fiscal_year") if year_values else None
        if isinstance(first_year, int):
            years.add(first_year)
    if not years:
        return None, None, None, ["period_absent"]
    if len(years) > 1:
        return None, None, None, ["multiple_periods_in_sentence"]
    year = next(iter(years))
    if base_year is not None and year <= base_year:
        return year, None, None, ["period_is_base_or_past_year"]
    for entry in year_values:
        if entry.get("fiscal_year") == year:
            return year, int(entry["index"]), float(entry["value"]), falsifiers
    return year, None, None, ["period_not_a_consumed_forecast_year"]


def _non_period_numbers(sentence: str) -> list[float]:
    """Numeric tokens outside period/date expressions (period years/dates are scrubbed)."""
    scrubbed = sentence.lower()
    scrubbed = re.sub(rf"\b{_MONTH_RE}\s+\d{{1,2}},?\s+(?:19|20)\d{{2}}\b", " ", scrubbed)
    scrubbed = re.sub(r"\b(?:19|20)\d{2}-\d{2}-\d{2}\b", " ", scrubbed)
    scrubbed = re.sub(r"\bfy\s?(?:\d{4}|\d{2})\b", " ", scrubbed)
    scrubbed = re.sub(r"\b(?:19|20)\d{2}\b", " ", scrubbed)
    out: list[float] = []
    for match in re.finditer(r"-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|-?\d+(?:\.\d+)?", scrubbed):
        try:
            out.append(float(match.group(0).replace(",", "")))
        except ValueError:
            continue
    return out


def _extract_observations(
    record: Mapping[str, Any],
    *,
    keywords: tuple[str, ...],
    year_values: Sequence[Mapping[str, Any]],
    base_year: int | None,
    existing_quotes: set[str],
    seen_quotes: set[str],
) -> tuple[list[dict], bool]:
    """Bound quantitative observations only; returns (observations, keyword_scoped).

    A sentence is decisive-eligible only with zero falsifiers: truly new quote,
    explicit issuer-forward unhedged language, metric bound to the single
    percentage and its revenue denominator, exactly one non-period number, a
    comparable (unadjusted, gross-total) basis, and one explicit period matching
    a specific consumed forecast year. Money amounts are never rescaled by
    historical revenue (no such denominator is accepted).
    """
    observations: list[dict] = []
    keyword_scoped = False
    seen_local: set[str] = set()
    for sentence in _sentences(record):
        low = sentence.lower()
        if not _sentence_supports_metric(low, keywords, quantitative=False):
            continue
        keyword_scoped = True
        if not _sentence_supports_metric(low, keywords, quantitative=True):
            continue
        quote = _norm_quote(sentence)
        if not quote or quote in seen_local:
            continue
        seen_local.add(quote)
        quote_new = quote not in existing_quotes and quote not in seen_quotes
        seen_quotes.add(quote)
        falsifiers: list[str] = []
        if not quote_new:
            falsifiers.append("quote_not_new_existing_evidence")
        if not re.search(r"\d", sentence):
            continue
        bound = _BOUND_FORWARD_RE.search(sentence) or _BOUND_REVERSE_RE.search(sentence)
        pct_matches = list(_PCT_RE.finditer(sentence))
        if bound is None:
            falsifiers.append("metric_not_bound_to_percentage")
            if not re.search(r"\bof\s+(?:net\s+sales|sales|revenue)\b", low):
                falsifiers.append("denominator_not_revenue_of_same_period")
        bound_raw = float(bound.group(1)) if bound else None
        value: float | None = None
        if bound_raw is not None and -0.5 <= bound_raw / 100.0 <= 2.0:
            value = bound_raw / 100.0
        elif pct_matches:
            try:
                candidate = float(pct_matches[0].group(1)) / 100.0
                value = candidate if -0.5 <= candidate <= 2.0 else None
            except ValueError:
                value = None
        numbers = _non_period_numbers(sentence)
        if (bound_raw is not None and (len(numbers) != 1 or abs(numbers[0] - bound_raw) > 1e-9)) or (bound is None and len(pct_matches) > 1):
            falsifiers.append("unrelated_number_in_sentence")
        if not _FORWARD_RE.search(sentence):
            falsifiers.append("historical_not_forward")
        if _HEDGED_RE.search(low):
            falsifiers.append("hedged_or_conditional")
        if _THIRD_PARTY_RE.search(low):
            falsifiers.append("third_party_attribution")
        if _BASIS_FALSIFIER_RE.search(low):
            falsifiers.append("adjusted_or_noncomparable_basis")
        if _SCOPE_FALSIFIER_RE.search(low):
            falsifiers.append("net_or_maintenance_capex_subset_scope")
        if not _sentence_supports_metric(low, keywords, quantitative=True):
            falsifiers.append("negated_disclosure")
        fiscal_year, forecast_index, specific_value, period_falsifiers = _sentence_period(sentence, year_values=year_values, base_year=base_year)
        falsifiers.extend(period_falsifiers)
        observations.append(
            {
                "evidence_id": str(record.get("evidence_id")),
                "value": value,
                "basis": "percent_of_revenue" if bound else "unbound",
                "denominator": _norm(bound.group(2)) if bound else None,
                "fiscal_year": fiscal_year,
                "forecast_index": forecast_index,
                "forecast_value": specific_value,
                "decisive_eligible": not falsifiers,
                "falsifiers": falsifiers,
                "quote_new": quote_new,
                "sentence": sentence[:240],
            }
        )
    return observations, keyword_scoped


def _contains_url(value: Any) -> bool:
    if isinstance(value, str):
        return bool(_URL_RE.search(value))
    if isinstance(value, Mapping):
        return any(_contains_url(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return any(_contains_url(v) for v in value)
    return False


def _validate_ai_payload(payload: Any, *, challenge_type: str, contested_metric: str) -> tuple[dict | None, list[str]]:
    reasons: list[str] = []
    if not isinstance(payload, Mapping):
        return None, ["ai_payload_not_object"]
    if _contains_url(payload):
        reasons.append("ai_payload_contains_url")
    template = _TEMPLATES[challenge_type]
    template_id = str(payload.get("template_id") or "").strip()
    if template_id not in template["template_ids"]:
        reasons.append("ai_template_id_not_allowed_for_challenge_type")
    target = payload.get("verification_target") if isinstance(payload.get("verification_target"), Mapping) else {}
    disclosure_type = str(target.get("disclosure_type") or "").strip()
    rationale = str(target.get("rationale") or "").strip()
    if len(disclosure_type) < 10:
        reasons.append("verification_target_disclosure_type_too_short")
    if len(rationale) < 20:
        reasons.append("verification_target_rationale_too_short")
    # The AI describes the disclosure in words; it must name the deterministic template
    # disclosure family, not invent an unrelated filing artefact.
    if disclosure_type and _norm(contested_metric) not in _norm(disclosure_type) and not any(
        word in _norm(disclosure_type) for word in ("capex", "capital expenditure", "revenue")
    ):
        reasons.append("verification_target_off_topic")
    test = payload.get("two_sided_test") if isinstance(payload.get("two_sided_test"), Mapping) else {}
    supports = str(test.get("supports_forecast_if") or "").strip()
    contradicts = str(test.get("contradicts_forecast_if") or "").strip()
    if len(supports) < 20:
        reasons.append("two_sided_test_supports_too_short")
    if len(contradicts) < 20:
        reasons.append("two_sided_test_contradicts_too_short")
    if supports and supports == contradicts:
        reasons.append("two_sided_test_not_two_sided")
    metric = str(payload.get("metric") or contested_metric).strip()
    if metric not in template["metrics"] and metric != contested_metric:
        reasons.append("ai_metric_not_allowed_for_challenge_type")
    if reasons:
        return None, reasons
    return (
        {
            "template_id": template_id,
            "disclosure_type": disclosure_type[:400],
            "rationale": rationale[:600],
            "supports_forecast_if": supports[:600],
            "contradicts_forecast_if": contradicts[:600],
            "decisive_basis": str(test.get("decisive_basis") or "")[:400],
        },
        [],
    )


def _usage_delta(ai_client: Any, before: Mapping[str, Any] | None) -> dict[str, Any]:
    if ai_client is None or not callable(getattr(ai_client, "usage_summary", None)):
        return {}
    try:
        after = ai_client.usage_summary()
    except Exception:  # pylint: disable=broad-except
        return {}
    if not isinstance(after, Mapping):
        return {}
    before = before if isinstance(before, Mapping) else {}

    def _num(mapping: Mapping[str, Any], key: str) -> float:
        try:
            return float(mapping.get(key) or 0.0)
        except (TypeError, ValueError):
            return 0.0

    return {
        "role": ROLE,
        "ok": True,
        "input_tokens": int(_num(after, "input_tokens") - _num(before, "input_tokens")),
        "output_tokens": int(_num(after, "output_tokens") - _num(before, "output_tokens")),
        "estimated_cost_usd": _num(after, "estimated_cost_usd") - _num(before, "estimated_cost_usd"),
        "estimated_cost_eur": _num(after, "estimated_cost_eur") - _num(before, "estimated_cost_eur"),
    }


def _result(**overrides: Any) -> dict:
    base: dict[str, Any] = {
        "schema": SCHEMA,
        "role": ROLE,
        "mode": "not_run",
        "selected_challenge": None,
        "challenge_type": None,
        "contested_metric": None,
        "forecast_values": [],
        "verification_target": None,
        "two_sided_test": None,
        "ai_call": {},
        "acquisition": {"attempted": False, "call_count": 0, "descriptor": None, "returned_count": 0},
        "verified_evidence": [],
        "decisive_evidence_ids": [],
        "rejected_evidence": [],
        "evidence_disposition": "none",
        "disposition": "manual_review",
        "revalidate_once": False,
        "manual_review_required": True,
        "clear_selected_challenge": False,
        "overwrite_forecast": False,
        "audit": {},
    }
    base.update(overrides)
    return base


def run_forecast_challenge_evidence_check(
    *,
    ai_client: OpenAIClient | None,
    adversarial_validation: dict,
    assumptions: list[dict],
    evidence: list[dict],
    profile: dict,
    subject: dict,
    as_of: Any,
    acquire_filing: Callable[[dict], Any] | None = None,
    max_output_tokens: int = 1200,
) -> dict:
    """One AI evidence-target step + one bounded acquisition + deterministic verification.

    ``acquire_filing`` is the orchestrator-owned adapter onto the existing primary
    issuer-filing routes; it receives only the deterministic descriptor built here
    (no AI-controlled URL/route/forms) and is called at most once. Returns verified
    evidence and audit instructions only: ``revalidate_once`` is true exclusively for
    new decisive evidence, in which case the orchestrator should append
    ``verified_evidence`` and re-run deterministic adversarial validation exactly
    once. Every other outcome leaves manual review in place.
    """
    profile = profile if isinstance(profile, Mapping) else {}
    subject = subject if isinstance(subject, Mapping) else {}
    assumptions = [row for row in (assumptions or []) if isinstance(row, Mapping)]
    evidence = [row for row in (evidence or []) if isinstance(row, Mapping)]
    as_of_date = _as_date(as_of) or datetime.now().date().isoformat()
    audit: dict[str, Any] = {"as_of": as_of_date, "existing_evidence_count": len(evidence), "reasons": []}

    rows = _challenge_rows(adversarial_validation if isinstance(adversarial_validation, Mapping) else {}, evidence=evidence, assumptions=assumptions, profile=profile)
    audit["eligible_challenge_count"] = sum(
        1 for row in rows if row.get("status") == "validated_material" and (row.get("credible_unresolved") or row.get("blocking") or row.get("manual_review_required"))
    )
    selected = select_highest_impact_credible_challenge(rows)
    if selected is None:
        audit["reasons"].append("no_credible_unresolved_challenge")
        return _result(
            mode="no_eligible_challenge",
            disposition="no_action",
            manual_review_required=False,
            evidence_disposition="none",
            audit=audit,
        )

    selected_view = {
        "challenge_id": selected.get("challenge_id"),
        "challenge_index": selected.get("challenge_index"),
        "assumption_metric": selected.get("assumption_metric"),
        "effective_severity": selected.get("effective_severity"),
        "credible_unresolved": bool(selected.get("credible_unresolved")),
        "blocking": bool(selected.get("blocking")),
        "basis_type": selected.get("basis_type"),
    }

    challenge_type, contested_metric = classify_forecast_challenge(selected, assumptions=assumptions)
    if challenge_type is None:
        audit["reasons"].append("unsupported_challenge_type")
        return _result(
            mode="unsupported_challenge_type",
            selected_challenge=selected_view,
            audit=audit,
        )
    contested_row = _assumption_map(assumptions).get(contested_metric or "")
    forecast_values = _forecast_values(contested_row)
    if contested_metric is None or not forecast_values:
        audit["reasons"].append("contested_assumption_missing_or_unquantified")
        return _result(
            mode="unsupported_challenge_type",
            selected_challenge=selected_view,
            challenge_type=challenge_type,
            contested_metric=contested_metric,
            audit=audit,
        )
    year_values, base_year, base_year_source = _year_values(contested_row, profile=profile, subject=subject, evidence=evidence)

    template = _TEMPLATES[challenge_type]
    audit["contested_assumption"] = {
        "metric": contested_metric,
        "values": forecast_values,
        "year_values": year_values,
        "base_period_year": base_year,
        "base_year_source": base_year_source,
    }
    audit["decisive_falsifiers"] = list(DECISIVE_FALSIFIERS)

    if ai_client is None:
        audit["reasons"].append("ai_unavailable")
        return _result(
            mode="ai_unavailable",
            selected_challenge=selected_view,
            challenge_type=challenge_type,
            contested_metric=contested_metric,
            forecast_values=forecast_values,
            audit=audit,
        )

    # --- The single AI step: pick one allowed template + phrase the two-sided test. ---
    raw = selected.get("raw") if isinstance(selected.get("raw"), Mapping) else {}
    context = {
        "subject": {key: subject.get(key) for key in ("company_id", "ticker", "cik", "name") if subject.get(key)},
        "as_of": as_of_date,
        "challenge": {
            "assumption_metric": selected.get("assumption_metric"),
            "effective_severity": selected.get("effective_severity"),
            "challenge": str(raw.get("challenge") or "")[:600],
            "mechanism_flaw": str(raw.get("mechanism_flaw") or raw.get("economic_mechanism") or selected.get("economic_mechanism") or "")[:600],
            "suggested_review": str(raw.get("suggested_review") or selected.get("suggested_review") or "")[:400],
        },
        "identified_challenge_type": challenge_type,
        "contested_metric": contested_metric,
        "forecast_year_values": year_values,
        "allowed_template_ids": list(template["template_ids"]),
        "template_disclosure_type": template["disclosure_type"],
        "constraints": [
            "Choose exactly one allowed template_id.",
            "Provide one verification_target naming the single primary disclosure that could resolve this challenge.",
            "Provide a two-sided test: supports_forecast_if and contradicts_forecast_if must describe opposite decisive outcomes of that same disclosure.",
            "Do not provide URLs, source routes, filing forms, query terms, or numeric thresholds; the caller derives all of those deterministically.",
            (
                "The disclosure must be an explicit issuer-forward capex percentage of revenue for one "
                "specific forecast fiscal year from forecast_year_values; historical, multi-year, "
                "adjusted-basis or money-amount disclosures are inconclusive by construction."
            ),
        ],
    }
    schema = {
        "template_id": "one of allowed_template_ids",
        "metric": contested_metric,
        "verification_target": {"disclosure_type": "single primary disclosure that could resolve the challenge", "rationale": "why this disclosure is decisive for this challenge"},
        "two_sided_test": {
            "supports_forecast_if": "what the disclosure shows if the forecast assumption is supported",
            "contradicts_forecast_if": "what the same disclosure shows if the assumption is contradicted",
            "decisive_basis": "why this disclosure, reconciled like-for-like, decides the challenge",
        },
    }
    before_usage = None
    if callable(getattr(ai_client, "usage_summary", None)):
        try:
            before_usage = ai_client.usage_summary()
        except Exception:  # pylint: disable=broad-except
            before_usage = None
    try:
        payload = ai_client.chat_json(
            ROLE,
            FORECAST_CHALLENGE_EVIDENCE_SYSTEM_PROMPT,
            (
                "Identify the single primary-disclosure verification target for the highest-impact "
                f"unresolved forecast challenge. Return JSON matching schema: {json.dumps(schema)}. "
                f"Context:\n{json.dumps(context, ensure_ascii=False, default=str)}"
            ),
            max_output_tokens=max_output_tokens,
        )
        ai_call = _usage_delta(ai_client, before_usage if isinstance(before_usage, Mapping) else None)
        ai_call.setdefault("ok", True)
    except OfflineViolation:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        audit["reasons"].append(f"ai_error:{type(exc).__name__}")
        return _result(
            mode="ai_error",
            selected_challenge=selected_view,
            challenge_type=challenge_type,
            contested_metric=contested_metric,
            forecast_values=forecast_values,
            ai_call={"role": ROLE, "ok": False, "error": f"{type(exc).__name__}: {exc}"},
            audit=audit,
        )

    validated_ai, ai_reasons = _validate_ai_payload(payload, challenge_type=challenge_type, contested_metric=contested_metric)
    if validated_ai is None:
        audit["reasons"].extend(ai_reasons)
        return _result(
            mode="ai_invalid",
            selected_challenge=selected_view,
            challenge_type=challenge_type,
            contested_metric=contested_metric,
            forecast_values=forecast_values,
            ai_call={**ai_call, "ok": False, "invalid_reasons": ai_reasons},
            audit=audit,
        )

    verification_target = {
        "template_id": validated_ai["template_id"],
        "challenge_type": challenge_type,
        "contested_metric": contested_metric,
        "disclosure_type": validated_ai["disclosure_type"],
        "rationale": validated_ai["rationale"],
        "source_route": "sec_filing_search",
        "forms": list(template["forms"]),
        "query_terms": list(template["query_terms"]),
    }
    two_sided_test = {
        "supports_forecast_if": validated_ai["supports_forecast_if"],
        "contradicts_forecast_if": validated_ai["contradicts_forecast_if"],
        "decisive_basis": validated_ai["decisive_basis"],
        "forecast_year_values": year_values,
        "year_tolerances": [
            {
                "index": entry["index"],
                "fiscal_year": entry["fiscal_year"],
                "forecast_value": entry["value"],
                "support_tolerance": _tolerances(float(entry["value"]))[0],
                "contradiction_tolerance": _tolerances(float(entry["value"]))[1],
            }
            for entry in year_values
        ],
        "decisive_falsifiers": list(DECISIVE_FALSIFIERS),
        "basis": (
            "deterministic comparison of a bound issuer-forward capex % of revenue for one explicit "
            "fiscal year against that year's consumed capex_pct_revenue assumption value; any falsifier "
            "makes the observation corroborative only"
        ),
    }

    # --- Bounded single acquisition through the caller's primary filing routes. ---
    descriptor: dict[str, Any] = {
        "request_id": "forecast_challenge_evidence",
        "source_route": "sec_filing_search",
        "company_id": subject.get("company_id") or profile.get("company_id"),
        "ticker": subject.get("ticker") or profile.get("ticker"),
        "cik": str(subject.get("cik") or profile.get("cik") or "") or None,
        "name": subject.get("name") or profile.get("name"),
        "forms": list(template["forms"]),
        "query_terms": list(template["query_terms"]),
        "max_items": 3,
        "max_filings": 1,
        "challenge_type": challenge_type,
        "template_id": validated_ai["template_id"],
        "metric": contested_metric,
        "as_of": as_of_date,
    }
    if acquire_filing is None:
        audit["reasons"].append("acquisition_unavailable")
        return _result(
            mode="acquisition_unavailable",
            selected_challenge=selected_view,
            challenge_type=challenge_type,
            contested_metric=contested_metric,
            forecast_values=forecast_values,
            verification_target=verification_target,
            two_sided_test=two_sided_test,
            ai_call=ai_call,
            acquisition={"attempted": False, "call_count": 0, "descriptor": descriptor, "returned_count": 0},
            audit=audit,
        )

    try:
        acquired = acquire_filing(dict(descriptor))
    except OfflineViolation:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        audit["reasons"].append(f"acquisition_error:{type(exc).__name__}")
        return _result(
            mode="acquisition_error",
            selected_challenge=selected_view,
            challenge_type=challenge_type,
            contested_metric=contested_metric,
            forecast_values=forecast_values,
            verification_target=verification_target,
            two_sided_test=two_sided_test,
            ai_call=ai_call,
            acquisition={"attempted": True, "call_count": 1, "descriptor": descriptor, "returned_count": 0, "error": f"{type(exc).__name__}: {exc}"},
            audit=audit,
        )

    records: list[Mapping[str, Any]] = []
    if isinstance(acquired, Mapping):
        for key in ("evidence", "items", "records", "results"):
            values = acquired.get(key)
            if isinstance(values, list) and values:
                records = [row for row in values if isinstance(row, Mapping)]
                break
        if not records and acquired.get("evidence_id"):
            records = [acquired]
    elif isinstance(acquired, list):
        records = [row for row in acquired if isinstance(row, Mapping)]
    records = records[:10]
    acquisition = {"attempted": True, "call_count": 1, "descriptor": descriptor, "returned_count": len(records)}

    # --- Deterministic verification of fresh, exact, subject-owned, dated, scoped evidence. ---
    existing_ids = {str(row.get("evidence_id")) for row in evidence if row.get("evidence_id")}
    subject_ids = _subject_identifiers(subject, profile)
    keywords = tuple(template["keywords"])
    existing_quotes = _existing_quotes(evidence)
    seen_quotes: set[str] = set()

    rejected: list[dict] = []
    observations_all: list[dict] = []
    for record in records:
        evidence_id = str(record.get("evidence_id") or "")
        reasons: list[str] = []
        if not evidence_id:
            reasons.append("missing_evidence_id")
        elif evidence_id in existing_ids:
            reasons.append("not_fresh_existing_evidence")
        if not _subject_owned(record, subject_ids):
            reasons.append("not_subject_owned")
        if not _record_date(record):
            reasons.append("undated_evidence")
        elif _future_dated(record, as_of_date):
            reasons.append("dated_after_as_of")
        if not _is_primary(record):
            reasons.append("not_primary_disclosure")
        observations, keyword_scoped = _extract_observations(
            record,
            keywords=keywords,
            year_values=year_values,
            base_year=base_year,
            existing_quotes=existing_quotes,
            seen_quotes=seen_quotes,
        )
        if not keyword_scoped:
            reasons.append("not_scoped_to_verification_target")
        elif not observations:
            reasons.append("no_quantitative_scoped_value")
        elif all(not observation["quote_new"] for observation in observations):
            # A new evidence_id carrying an already-seen quote is not new evidence.
            reasons.append("quote_not_new_existing_evidence")
        if reasons:
            rejected.append({"evidence_id": evidence_id or None, "reasons": reasons})
            continue
        for observation in observations:
            specific = observation.get("forecast_value")
            if not observation["decisive_eligible"] or observation.get("value") is None or specific is None:
                observation["classification"] = "corroborative"
                observation["difference"] = None
            else:
                support_tol, contradict_tol = _tolerances(float(specific))
                difference = abs(float(observation["value"]) - float(specific))
                if difference <= support_tol:
                    observation["classification"] = "support"
                elif difference > contradict_tol:
                    observation["classification"] = "contradict"
                else:
                    observation["classification"] = "inconclusive"
                observation["difference"] = difference
            observations_all.append(observation)

    audit["observations"] = observations_all
    audit["rejected_count"] = len(rejected)
    support_ids = list(dict.fromkeys(o["evidence_id"] for o in observations_all if o["classification"] == "support"))
    contradict_ids = list(dict.fromkeys(o["evidence_id"] for o in observations_all if o["classification"] == "contradict"))
    corroborative_ids = list(dict.fromkeys(o["evidence_id"] for o in observations_all if o["classification"] in {"corroborative", "inconclusive"}))
    by_id = {str(record.get("evidence_id")): dict(record) for record in records if record.get("evidence_id")}
    # Uncontested requirement: distinct decisive values for the same consumed year
    # contest each other even when both land on the same side of a tolerance.
    decisive_by_index: dict[Any, set[float]] = {}
    for observation in observations_all:
        if observation["classification"] in {"support", "contradict"} and observation.get("value") is not None:
            decisive_by_index.setdefault(observation.get("forecast_index"), set()).add(round(float(observation["value"]), 6))
    contested_duplicate = any(len(values) > 1 for values in decisive_by_index.values())
    if contested_duplicate:
        audit["reasons"].append("contested_duplicate_value_for_same_year")

    if contested_duplicate or (support_ids and contradict_ids):
        audit["reasons"].append("mixed_decisive_evidence")
        return _result(
            mode="acquired",
            selected_challenge=selected_view,
            challenge_type=challenge_type,
            contested_metric=contested_metric,
            forecast_values=forecast_values,
            verification_target=verification_target,
            two_sided_test=two_sided_test,
            ai_call=ai_call,
            acquisition=acquisition,
            rejected_evidence=rejected,
            evidence_disposition="mixed",
            audit=audit,
        )

    decisive_ids = support_ids or contradict_ids
    if decisive_ids:
        disposition_name = "decisive_support" if support_ids else "decisive_contradiction"
        audit["reasons"].append(disposition_name)
        return _result(
            mode="acquired",
            selected_challenge=selected_view,
            challenge_type=challenge_type,
            contested_metric=contested_metric,
            forecast_values=forecast_values,
            verification_target=verification_target,
            two_sided_test=two_sided_test,
            ai_call=ai_call,
            acquisition=acquisition,
            verified_evidence=[by_id[eid] for eid in decisive_ids if eid in by_id],
            decisive_evidence_ids=decisive_ids,
            rejected_evidence=rejected,
            evidence_disposition=disposition_name,
            disposition="revalidate_once",
            revalidate_once=True,
            audit=audit,
        )

    if corroborative_ids:
        audit["reasons"].append("merely_corroborative_evidence")
        evidence_disposition = "corroborative_only"
    elif observations_all:
        audit["reasons"].append("no_quantitative_scoped_value")
        evidence_disposition = "insufficient"
    else:
        audit["reasons"].append("no_verified_scoped_evidence")
        evidence_disposition = "insufficient" if records else "none"
    audit["corroborative_evidence_ids"] = corroborative_ids
    return _result(
        mode="acquired",
        selected_challenge=selected_view,
        challenge_type=challenge_type,
        contested_metric=contested_metric,
        forecast_values=forecast_values,
        verification_target=verification_target,
        two_sided_test=two_sided_test,
        ai_call=ai_call,
        acquisition=acquisition,
        rejected_evidence=rejected,
        evidence_disposition=evidence_disposition,
        audit=audit,
    )


__all__ = [
    "DECISIVE_FALSIFIERS",
    "FORECAST_CHALLENGE_EVIDENCE_SYSTEM_PROMPT",
    "ROLE",
    "SCHEMA",
    "classify_forecast_challenge",
    "run_forecast_challenge_evidence_check",
    "select_highest_impact_credible_challenge",
]
