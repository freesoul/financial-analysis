"""Milestone 7.2G-R9 — business-specific operating drivers and two-factor forecasts.

This module extracts deterministic operating drivers from evidence text (subscribers,
ARPU, units, price, occupancy, store count, take rate, backlog), validates them and,
only when a complete reconciled two-factor path exists, derives a revenue-growth path.
It is pure and offline: no AI, network access or hidden assumptions.

Design rules
------------
* A two-factor path (``subscribers x ARPU`` or ``units x price``) is quantitative only
  when both factors are individually validated, unit/currency consistent, belong to the
  same segment and period, and their product reconciles to reported segment revenue
  within :data:`RECONCILIATION_TOLERANCE` (5%). Otherwise the pair is refused.
* Missing values never become zero: absent data is represented by ``None`` with a
  ``refused``/``qualitative`` status and an explicit refusal/limitation.
* Historical drivers alone never justify a forward volume/price path. The forecast is
  available only when a validated forward path is supplied for **both** factors.
* Multi-segment forecasts require complete, non-overlapping segment revenue coverage;
  partial coverage refuses the company-level quantitative path.
* Output ordering and ids are deterministic and independent of evidence order. Issuer
  identity is never used as an economic input.

Public API
----------
:class:`OperatingDriver`
:func:`extract_operating_drivers`
:func:`propose_driver_forecast`
:func:`apply_driver_forecast`
"""
# ruff: noqa: E501

from __future__ import annotations

import copy
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime

RECONCILIATION_TOLERANCE = 0.05
CONTRADICTION_TOLERANCE = 0.01

_MONETARY_SCALES = (1.0, 1e3, 1e6, 1e9)
_MONETARY_SCALE_LABELS = {1.0: "absolute", 1e3: "thousand", 1e6: "million", 1e9: "billion"}
_SCALE_FACTORS = {
    "thousand": 1e3,
    "k": 1e3,
    "million": 1e6,
    "mn": 1e6,
    "billion": 1e9,
    "bn": 1e9,
    "trillion": 1e12,
}
_CURRENCY_SYMBOLS = {"$": "USD", "US$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY"}
_CURRENCY_CODES = frozenset(
    {
        "USD",
        "EUR",
        "GBP",
        "JPY",
        "CNY",
        "CAD",
        "AUD",
        "CHF",
        "INR",
        "KRW",
        "BRL",
        "SEK",
        "NOK",
        "DKK",
        "HKD",
        "SGD",
    }
)

_DRIVER_UNITS = {
    "subscribers": "subscribers",
    "arpu": "currency/subscriber",
    "units": "units",
    "price": "currency/unit",
    "occupancy": "fraction",
    "stores": "stores",
    "take_rate": "fraction",
    "backlog": "currency",
}
_STOCK_COUNT_KINDS = frozenset({"subscribers", "stores"})
_MONETARY_KINDS = frozenset({"arpu", "price", "backlog"})
_RATE_KINDS = frozenset({"occupancy", "take_rate"})
_PAIR_DEFINITIONS = (("subscribers", "arpu"), ("units", "price"))
_BASIS_RANK = {"average": 0, "period": 1, "point_in_time": 2, "annual": 3, "unstated": 9}
_SEGMENT_META_KEYS = frozenset({"consolidated_revenue", "total_revenue", "currency", "reporting_currency", "revenue_unit"})

_I = re.IGNORECASE
_NUMBER = r"(?P<value>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
_SCALE = r"(?:\s*(?P<scale>trillion|billion|million|thousand|bn|mn|k)\b)?"
_CURRENCY = r"(?P<currency>US\$|[$€£¥]|USD|EUR|GBP|JPY|CNY|CAD|AUD|CHF|INR|KRW|BRL|SEK|NOK|DKK|HKD|SGD)"
_MONTH_DATE = (
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December|"
    r"Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?\s+\d{1,2},?\s+\d{4}"
)
_PERIOD_PATTERNS = (
    re.compile(rf"(?:fiscal\s+)?(?:year|quarter|three\s+months|six\s+months|nine\s+months|period)\s+ended\s+({_MONTH_DATE})", _I),
    re.compile(rf"(?:as\s+of|at)\s+({_MONTH_DATE})", _I),
    re.compile(r"\bFY\s?(\d{4})\b", _I),
    re.compile(r"(?:full[-\s]?year|fiscal\s+year|calendar\s+year|year)\s+(\d{4})\b", _I),
    re.compile(r"(?:year|quarter|period)\s+ended\s+(?:\w+\s+\d{1,2},?\s+)?(\d{4})\b", _I),
    re.compile(r"\b(?:fiscal|calendar)\s+(\d{4})\b", _I),
)

_SUBSCRIBER_PATTERNS = (
    re.compile(rf"\b(?:ending\s+|average\s+)?(?:(?:paid|active|total|streaming)\s+)*subscribers?\s+(?:of|were|was|totaled|reached|stood\s+at)\s+{_NUMBER}{_SCALE}", _I),
    re.compile(rf"\b{_NUMBER}{_SCALE}\s+(?:(?:paid|active|total|streaming|ending|average)\s+)*subscribers?\b", _I),
    re.compile(rf"\b(?:ending\s+|average\s+)?(?:(?:paid|active|total|streaming)\s+)*subscriber\s+count\s+(?:of|was|is|totaled|reached)?\s*{_NUMBER}{_SCALE}", _I),
)
_UNIT_PATTERNS = (
    re.compile(rf"\b{_NUMBER}{_SCALE}\s+(?:units?|shipments?)\b", _I),
    re.compile(rf"\b(?:units?|shipments?)\s+(?:sold|shipped|delivered)\s+(?:of|were|was|totaled|reached)?\s*{_NUMBER}{_SCALE}", _I),
    re.compile(rf"\b(?:unit|shipment)\s+volume\s+(?:of|was|is|totaled|reached)\s+{_NUMBER}{_SCALE}", _I),
)
_STORE_PATTERNS = (
    re.compile(rf"\b{_NUMBER}{_SCALE}\s+(?:stores?|store\s+locations?|retail\s+locations?)\b", _I),
    re.compile(rf"\b(?:store\s+count|number\s+of\s+stores)\s+(?:of|was|is|totaled|reached)?\s*{_NUMBER}{_SCALE}", _I),
)
_ARPU_PATTERNS = (
    re.compile(rf"\b(?:ARPU|average\s+revenue\s+per\s+(?:user|subscriber|member|customer))\s*(?:of|was|is|at|:|=)?\s*{_CURRENCY}\s*{_NUMBER}{_SCALE}", _I),
    re.compile(rf"\b(?:ARPU|average\s+revenue\s+per\s+(?:user|subscriber|member|customer))\s*(?:of|was|is|at|:|=)?\s*{_NUMBER}{_SCALE}\s*{_CURRENCY}", _I),
    re.compile(rf"{_CURRENCY}\s*{_NUMBER}{_SCALE}\s*(?:of\s+)?(?:ARPU|average\s+revenue\s+per\s+(?:user|subscriber|member|customer))\b", _I),
    re.compile(rf"\b(?:ARPU|average\s+revenue\s+per\s+(?:user|subscriber|member|customer))\s*(?:of|was|is|at|:|=)?\s*{_NUMBER}{_SCALE}", _I),
)
_PRICE_PATTERNS = (
    re.compile(
        rf"\b(?:average\s+selling\s+price|selling\s+price|unit\s+price|price\s+per\s+unit|subscription\s+price|average\s+price|price)\s*(?:of|was|is|at|:|=)?\s*{_CURRENCY}\s*{_NUMBER}{_SCALE}", _I
    ),
    re.compile(
        rf"\b(?:average\s+selling\s+price|selling\s+price|unit\s+price|price\s+per\s+unit|subscription\s+price|average\s+price|price)\s*(?:of|was|is|at|:|=)?\s*{_NUMBER}{_SCALE}\s*{_CURRENCY}", _I
    ),
    re.compile(rf"{_CURRENCY}\s*{_NUMBER}{_SCALE}\s+(?:average\s+selling\s+price|selling\s+price|unit\s+price|price\s+per\s+unit)\b", _I),
    re.compile(rf"\b(?:average\s+selling\s+price|selling\s+price|unit\s+price|price\s+per\s+unit|subscription\s+price|average\s+price|price)\s*(?:of|was|is|at|:|=)?\s*{_NUMBER}{_SCALE}", _I),
)
_OCCUPANCY_PATTERNS = (
    re.compile(rf"\boccupancy(?:\s+rate)?\s*(?:of|was|is|at|:|=)?\s*{_NUMBER}\s*(?:%|percent\b)", _I),
    re.compile(rf"\b{_NUMBER}\s*(?:%|percent\b)\s+occupancy(?:\s+rate)?\b", _I),
)
_TAKE_RATE_PATTERNS = (
    re.compile(rf"\btake[-\s]?rate\s*(?:of|was|is|at|:|=)?\s*{_NUMBER}\s*(?:%|percent\b)", _I),
    re.compile(rf"\b{_NUMBER}\s*(?:%|percent\b)\s+take[-\s]?rate\b", _I),
)
_BACKLOG_PATTERNS = (
    re.compile(rf"\bbacklog\s*(?:of|was|is|totaled|reached|stood\s+at|:|=)?\s*{_CURRENCY}\s*{_NUMBER}{_SCALE}", _I),
    re.compile(rf"\bbacklog\s*(?:of|was|is|totaled|reached|stood\s+at|:|=)?\s*{_NUMBER}{_SCALE}\s*{_CURRENCY}", _I),
    re.compile(rf"{_CURRENCY}\s*{_NUMBER}{_SCALE}\s+backlog\b", _I),
    re.compile(rf"\bbacklog\s*(?:of|was|is|totaled|reached|stood\s+at|:|=)?\s*{_NUMBER}{_SCALE}", _I),
)
_PATTERN_GROUPS = (
    ("subscribers", _SUBSCRIBER_PATTERNS),
    ("units", _UNIT_PATTERNS),
    ("stores", _STORE_PATTERNS),
    ("arpu", _ARPU_PATTERNS),
    ("price", _PRICE_PATTERNS),
    ("occupancy", _OCCUPANCY_PATTERNS),
    ("take_rate", _TAKE_RATE_PATTERNS),
    ("backlog", _BACKLOG_PATTERNS),
)


@dataclass(frozen=True)
class OperatingDriver:
    """One validated, qualitative or refused operating driver with provenance."""

    driver_id: str
    kind: str
    segment: str | None
    period_start: str | None
    period_end: str
    value: float | None
    unit: str
    currency: str | None
    basis: str
    evidence_ids: tuple[str, ...]
    status: str
    limitations: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {
            "driver_id": self.driver_id,
            "kind": self.kind,
            "segment": self.segment,
            "period_start": self.period_start,
            "period_end": self.period_end,
            "value": self.value,
            "unit": self.unit,
            "currency": self.currency,
            "basis": self.basis,
            "evidence_ids": list(self.evidence_ids),
            "status": self.status,
            "limitations": list(self.limitations),
        }


@dataclass
class _Candidate:
    kind: str
    value: float | None
    currency: str | None
    segment: str | None
    period_start: str | None
    period_end: str
    basis: str
    evidence_ids: set[str] = field(default_factory=set)
    status: str = "validated"
    limitations: list[str] = field(default_factory=list)
    reason: str | None = None


@dataclass(frozen=True)
class _RawFact:
    kind: str
    value: float
    currency: str | None
    start: int
    end: int


# --- public extraction --------------------------------------------------------------------


def extract_operating_drivers(*, classification: dict, segment_financials: dict, evidence: list[dict], as_of) -> dict:
    """Extract and validate business-specific operating drivers from evidence.

    ``classification`` is the classification payload (``segment_classifications`` is used as a
    fallback when ``segment_financials`` carries no segments). ``segment_financials`` may be a
    ``{"segments": [...]}`` payload, a ``{name: {"revenue": ...}}`` mapping, a plain list of
    segment rows, or ``{"consolidated_revenue": ...}``. ``evidence`` records are dictionaries
    with ``evidence_id`` and ``text``; ``published_at``/``available_at`` records after ``as_of``
    are ignored. ``as_of`` may be a ``date``, ``datetime`` or ISO date string.

    Returns::

        {
          "available": bool,
          "drivers": [OperatingDriver.as_dict()],
          "pairs": [{pair_id, volume, price, volume_kind, price_kind, segment, period_end,
                     computed_revenue, reported_revenue, reported_revenue_absolute,
                     revenue_scale, reported_revenue_unit, difference_pct, tolerance,
                     reconciled, status, reason, currency, evidence_ids, basis, limitations}],
          "coverage": {multi_segment, scope, segments, total_revenue, covered_revenue,
                       coverage_fraction, complete, remainder_revenue, basis},
          "refusals": [{stage, reason, detail, driver_id?, pair_id?, evidence_ids}],
          "limitations": [str],
          "provenance": {...},
        }

    A pair is quantitative (``status="validated"``, ``reconciled=True``) only when the
    product of both factors matches reported segment revenue within
    :data:`RECONCILIATION_TOLERANCE`; otherwise it is returned as ``refused`` with a reason.
    """
    cutoff = _as_date(as_of)
    segment_rows, consolidated_revenue = _normalise_segment_rows(classification, segment_financials)
    segment_names = [row["name"] for row in segment_rows]
    usable_evidence = _usable_evidence(evidence, cutoff)
    candidates: list[_Candidate] = []
    for evidence_id, record in usable_evidence:
        candidates.extend(_candidates_from_record(evidence_id, record, cutoff, segment_names))

    drivers, conflict_refusals = _finalise_candidates(candidates)
    pairs, pair_refusals = _build_pairs(drivers, segment_rows, consolidated_revenue)
    coverage = _coverage(segment_rows, pairs, consolidated_revenue)

    limitations: list[str] = []
    if not candidates:
        limitations.append("no operating-driver vocabulary was found in the usable evidence; no quantitative driver path is available")
    if not segment_rows:
        limitations.append("segment financials are unavailable; segment-level reconciliation and multi-segment coverage cannot be assessed")
    if segment_names and not any(pair["reconciled"] for pair in pairs):
        limitations.append("no two-factor pair reconciles to reported segment revenue within the 5% tolerance")
    if coverage["multi_segment"] and not coverage["complete"]:
        limitations.append(f"multi-segment revenue coverage is incomplete ({_format_fraction(coverage['coverage_fraction'])}); a company-level quantitative driver path is refused")
    if any(driver["status"] == "qualitative" for driver in drivers):
        limitations.append("some parsed drivers are qualitative (period/basis/scope not explicit) and are excluded from quantitative reconciliation")
    for pair in pairs:
        limitations.extend(pair["limitations"])

    refusals = [*conflict_refusals, *pair_refusals]
    return {
        "available": any(driver["status"] == "validated" for driver in drivers),
        "drivers": drivers,
        "pairs": pairs,
        "coverage": coverage,
        "refusals": _sorted_refusals(refusals),
        "limitations": _dedupe(limitations),
        "provenance": {
            "as_of": cutoff.isoformat(),
            "extraction": "deterministic_regex_vocabulary",
            "vocabulary": sorted(_DRIVER_UNITS),
            "reconciliation_tolerance": RECONCILIATION_TOLERANCE,
            "contradiction_tolerance": CONTRADICTION_TOLERANCE,
            "evidence_count": len(usable_evidence),
            "segment_count": len(segment_rows),
            "consolidated_revenue": consolidated_revenue,
            "consolidated_revenue_source": "explicit" if isinstance(segment_financials, dict) and segment_financials.get("consolidated_revenue") is not None else "sum_of_segments_or_single_segment",
        },
    }


# --- public forecasting -------------------------------------------------------------------


def propose_driver_forecast(*, drivers: dict, history: list[dict], horizon: int, forward_guidance: dict | None = None) -> dict:
    """Derive a two-factor revenue-growth path when both forward factors are sourced.

    ``drivers`` is the output of :func:`extract_operating_drivers`. ``history`` is a list of
    historical rows with ``period_end`` and revenue in ``revenue`` or ``metrics.revenue``.
    ``forward_guidance`` must supply a **validated** forward path for both components::

        {
          "subscribers": {"status": "validated", "source": "...", "values": [...]},
          "arpu": {"status": "validated", "source": "...", "values": [...], "currency": "USD"},
          # or per segment:
          "subscribers": {"segments": {"Streaming": {...}, "Devices": {...}}},
          # or a flat list of yearly rows:
          "drivers": [{"kind": "units", "year": 2027, "value": 2.2e6,
                       "status": "validated", "source": "..."}],
        }

    A path entry may use ``values`` (absolute, starting at ``start_year`` or the forecast start),
    ``year_values`` (mapping year -> value), ``growth_rates`` plus ``base_value``, or a sourced
    scalar ``value``. Every entry needs a non-empty ``source`` and ``status="validated"``.

    Returns::

        {
          "available": bool,
          "revenue_growth": [fraction per year],
          "basis": [{year, volume, price, source, ...}],
          "refusals": [...],
          "limitations": [...],
          "pair_id"/"pair_ids", "segment"/"segments", "base_revenue", "base_year",
          "currency", "evidence_ids",
        }

    If either forward factor is missing or unvalidated the function refuses: it never
    extrapolates historical drivers or inserts zero paths.
    """
    horizon = int(horizon)
    if horizon < 1:
        raise ValueError("horizon must be at least 1")
    drivers = drivers if isinstance(drivers, dict) else {}
    limitations = [str(item) for item in drivers.get("limitations") or [] if item]
    selected, selection_refusal = _select_pairs(drivers)
    if selection_refusal is not None:
        return _unavailable_forecast([selection_refusal], limitations)

    latest = _latest_history_revenue(history)
    if latest is None:
        pair_years = [int(pair["period_end"][:4]) for pair in selected if str(pair.get("period_end") or "")[:4].isdigit()]
        if not pair_years:
            return _unavailable_forecast([_refusal("history_revenue_unavailable", "no usable historical revenue and no driver period is available to anchor year 1", stage="forecast")], limitations)
        base_year = max(pair_years)
        limitations.append("historical revenue is unavailable; year-1 growth is anchored to the reconciled driver revenue and the driver period end")
    else:
        base_year = latest[0].year

    start_year = base_year + 1
    coverage = drivers.get("coverage") or {}
    segment_count = len(coverage.get("segments") or []) or 1
    resolved: list[dict] = []
    for pair in selected:
        volume_path, volume_refusal = _resolve_forward_path(forward_guidance, pair["volume_kind"], pair, horizon, start_year, segment_count, pair.get("volume_value"))
        if volume_refusal is not None:
            return _unavailable_forecast([volume_refusal], limitations)
        price_path, price_refusal = _resolve_forward_path(forward_guidance, pair["price_kind"], pair, horizon, start_year, segment_count, pair.get("price_value"))
        if price_refusal is not None:
            return _unavailable_forecast([price_refusal], limitations)
        resolved.append({"pair": pair, "volume": volume_path, "price": price_path})

    currencies = {row["price"]["currency"] for row in resolved if row["price"].get("currency")}
    if len(currencies) > 1:
        return _unavailable_forecast([_refusal("mixed_currency_segments", f"segment revenue paths are expressed in multiple currencies: {sorted(currencies)}", stage="forecast")], limitations)
    currency = next(iter(currencies), None)

    base_revenue = sum(float(row["pair"]["reported_revenue_absolute"]) for row in resolved)
    if base_revenue <= 0:
        return _unavailable_forecast([_refusal("nonpositive_base_revenue", "reconciled driver revenue is not positive", stage="forecast")], limitations)
    if latest is not None:
        history_scale, _history_difference = _match_absolute_scale(latest[1], base_revenue)
        if history_scale is None:
            return _unavailable_forecast(
                [
                    _refusal(
                        "history_base_does_not_reconcile",
                        f"latest historical revenue {latest[1]:.6g} does not match reconciled driver revenue {base_revenue:.6g} at 1/1e3/1e6/1e9 scale within {RECONCILIATION_TOLERANCE:.0%}",
                        stage="forecast",
                    )
                ],
                limitations,
            )
        if history_scale != 1.0:
            limitations.append(f"historical revenue is expressed in {_MONETARY_SCALE_LABELS[history_scale]} units; scale reconciled to the driver base")

    segment_revenue_paths: list[list[float]] = []
    for row in resolved:
        pair = row["pair"]
        volume_values = row["volume"]["values"]
        price_values = row["price"]["values"]
        segment_revenue_paths.append([float(volume) * float(price) for volume, price in zip(volume_values, price_values, strict=True)])
        limitations.extend(row["volume"].get("limitations") or [])
        limitations.extend(row["price"].get("limitations") or [])
        if pair.get("limitations"):
            limitations.extend(pair["limitations"])
        if str(pair["period_end"])[:4] != str(base_year):
            limitations.append(f"segment {pair.get('segment') or 'consolidated'} driver period {pair['period_end']} differs from the forecast base year {base_year}")

    total_path = [sum(path[index] for path in segment_revenue_paths) for index in range(horizon)]
    revenue_growth: list[float] = []
    previous = base_revenue
    for value in total_path:
        revenue_growth.append(round(value / previous - 1.0, 10))
        previous = value

    basis = _forecast_basis(resolved, start_year)
    evidence_ids = sorted({eid for row in resolved for ids in (row["pair"].get("evidence_ids") or [], row["volume"].get("evidence_ids") or [], row["price"].get("evidence_ids") or []) for eid in ids})
    multi = len(resolved) > 1
    if multi:
        limitations.append("company revenue path is the sum of complete, non-overlapping segment two-factor paths")
    limitations.append("revenue growth is derived from sourced forward volume and price paths; historical driver trends are not extrapolated")
    return {
        "available": True,
        "revenue_growth": revenue_growth,
        "basis": basis,
        "refusals": [],
        "limitations": _dedupe(limitations),
        "pair_id": None if multi else resolved[0]["pair"]["pair_id"],
        "pair_ids": [row["pair"]["pair_id"] for row in resolved],
        "segment": None if multi else resolved[0]["pair"].get("segment"),
        "segments": [row["pair"].get("segment") for row in resolved] if multi else None,
        "base_revenue": round(base_revenue, 6),
        "base_year": base_year,
        "currency": currency,
        "evidence_ids": evidence_ids,
    }


# --- public application -------------------------------------------------------------------


def apply_driver_forecast(*, assumptions: list[dict], driver_forecast: dict) -> tuple[list[dict], dict]:
    """Replace the existing ``revenue_growth`` values with a validated driver path, once.

    The input list is deep-copied. The replacement is surgical: only the single
    ``revenue_growth`` assumption row is changed, no row is appended, and the prior values and
    provenance are preserved both in the returned ``meta`` and in the row's ``driver_forecast``
    block. A second application is refused. An unavailable or horizon-mismatched forecast
    leaves the assumptions untouched and records the refusal in ``meta``.

    ``meta`` records ``applied``, ``replaced``, ``refused``, ``already_applied``,
    ``prior_values``, ``prior_provenance``, ``new_values``, ``pair_id`` and ``evidence_ids``.
    """
    rows = copy.deepcopy(list(assumptions or []))
    forecast = driver_forecast if isinstance(driver_forecast, dict) else {}
    meta = {
        "available": bool(forecast.get("available")),
        "applied": False,
        "replaced": False,
        "refused": False,
        "already_applied": False,
        "metric": "revenue_growth",
        "reasons": [],
        "prior_values": None,
        "prior_provenance": None,
        "new_values": None,
        "pair_id": forecast.get("pair_id"),
        "pair_ids": list(forecast.get("pair_ids") or []),
        "evidence_ids": list(forecast.get("evidence_ids") or []),
    }
    if not forecast.get("available"):
        meta["refused"] = True
        reasons = [str(item.get("reason")) for item in forecast.get("refusals") or [] if isinstance(item, dict) and item.get("reason")]
        meta["reasons"] = reasons or ["driver_forecast_unavailable"]
        return rows, meta

    growth = forecast.get("revenue_growth")
    if not isinstance(growth, list) or not growth or any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) for value in growth):
        meta["refused"] = True
        meta["reasons"] = ["driver_forecast_revenue_growth_invalid"]
        return rows, meta

    matches = [row for row in rows if isinstance(row, dict) and row.get("metric") == "revenue_growth"]
    if not matches:
        meta["refused"] = True
        meta["reasons"] = ["revenue_growth_assumption_row_missing"]
        return rows, meta
    if len(matches) > 1:
        meta["refused"] = True
        meta["reasons"] = ["multiple_revenue_growth_assumption_rows"]
        return rows, meta
    row = matches[0]
    if row.get("driver_forecast"):
        meta["refused"] = True
        meta["already_applied"] = True
        meta["reasons"] = ["driver_forecast_already_applied"]
        return rows, meta

    raw_prior = row.get("values")
    prior_values = copy.deepcopy(list(raw_prior)) if isinstance(raw_prior, (list, tuple)) else None
    if prior_values is None or len(prior_values) != len(growth):
        meta["refused"] = True
        meta["reasons"] = [f"horizon_mismatch:{len(prior_values) if prior_values is not None else 'missing'}_vs_{len(growth)}"]
        return rows, meta
    prior_provenance = row.get("provenance")
    prior_evidence_ids = copy.deepcopy(row.get("evidence_ids"))
    new_values = [round(float(value), 10) for value in growth]
    pair_ids = list(forecast.get("pair_ids") or ([forecast.get("pair_id")] if forecast.get("pair_id") else []))
    source = "; ".join(str(item.get("source")) for item in forecast.get("basis") or [] if item.get("source"))
    row["values"] = new_values
    row["provenance"] = "derived_calculation"
    row["evidence_ids"] = list(forecast.get("evidence_ids") or [])
    row["rationale"] = (
        f"Revenue growth derived from reconciled two-factor operating drivers ({', '.join(pair_ids) or 'validated pair'}); sourced forward volume and price paths, not historical extrapolation."
    )
    row["mechanism"] = "two-factor operating driver path: revenue_t = volume_t x price_t reconciled to reported segment revenue"
    row["uncertainty"] = {"basis": "two-factor operating driver forecast", "pair_ids": pair_ids, "sources": source or None}
    row["driver_forecast"] = {
        "applied": True,
        "pair_ids": pair_ids,
        "prior_values": prior_values,
        "prior_provenance": prior_provenance,
        "prior_evidence_ids": prior_evidence_ids,
        "sources": source or None,
    }
    meta.update(
        {
            "applied": True,
            "replaced": True,
            "prior_values": prior_values,
            "prior_provenance": prior_provenance,
            "new_values": new_values,
            "reasons": [],
        }
    )
    return rows, meta


# --- parsing --------------------------------------------------------------------------------


def _as_date(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    parsed = _parse_iso_date(value)
    if parsed is None:
        raise ValueError(f"as_of must be an ISO date, got {value!r}")
    return parsed


def _parse_iso_date(value) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _parse_month_date(text: str) -> date | None:
    cleaned = re.sub(r"\s+", " ", text.strip()).replace("Sept", "Sep")
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%B %d %Y", "%b %d %Y"):
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    return None


def _period_from_match(match: re.Match) -> date | None:
    raw = match.group(1)
    if re.fullmatch(r"\d{4}", raw):
        return date(int(raw), 12, 31)
    return _parse_month_date(raw)


def _period_from_value(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if value is None:
        return None
    text = str(value).strip()
    iso = _parse_iso_date(text)
    if iso is not None:
        return iso
    if re.fullmatch(r"\d{4}", text):
        return date(int(text), 12, 31)
    for pattern in _PERIOD_PATTERNS:
        match = pattern.search(text)
        if match:
            parsed = _period_from_match(match)
            if parsed is not None:
                return parsed
    return None


def _nearest_period(text: str, anchor: int) -> date | None:
    best: tuple[tuple[int, int], date] | None = None
    for pattern in _PERIOD_PATTERNS:
        for match in pattern.finditer(text):
            parsed = _period_from_match(match)
            if parsed is None:
                continue
            distance = abs((match.start() + match.end()) // 2 - anchor)
            key = (distance, -match.start())
            if best is None or key < best[0]:
                best = (key, parsed)
    return best[1] if best else None


def _record_period(record: dict, metadata: dict) -> tuple[date | None, str | None]:
    for key in ("period_end", "fiscal_period_end", "period", "as_of"):
        value = record.get(key) if record.get(key) is not None else metadata.get(key)
        parsed = _period_from_value(value)
        if parsed is not None:
            return parsed, _period_start_from_record(record, metadata)
    return None, _period_start_from_record(record, metadata)


def _period_start_from_record(record: dict, metadata: dict) -> str | None:
    for key in ("period_start", "fiscal_period_start"):
        value = record.get(key) if record.get(key) is not None else metadata.get(key)
        parsed = _period_from_value(value)
        if parsed is not None:
            return parsed.isoformat()
    return None


def _usable_evidence(evidence: list[dict], cutoff: date) -> list[tuple[str, dict]]:
    records: list[tuple[str, dict]] = []
    for index, record in enumerate(evidence or []):
        if not isinstance(record, dict):
            continue
        evidence_id = str(record.get("evidence_id") or f"evidence_{index}")
        published = _period_from_value(record.get("published_at") or record.get("available_at") or record.get("retrieved_at"))
        if published is not None and published > cutoff:
            continue
        records.append((evidence_id, record))
    return sorted(records, key=lambda item: (item[0], str(item[1].get("text") or "")))


def _candidates_from_record(evidence_id: str, record: dict, cutoff: date, segment_names: list[str]) -> list[_Candidate]:
    text = str(record.get("text") or "")
    if not text:
        return []
    metadata = record.get("metadata") if isinstance(record.get("metadata"), dict) else {}
    record_currency = _normalise_currency(record.get("currency") or metadata.get("currency"))
    record_period, record_period_start = _record_period(record, metadata)
    segment = _segment_for_record(text, record, metadata, segment_names)
    candidates: list[_Candidate] = []
    for kind, patterns in _PATTERN_GROUPS:
        for fact in _collect_facts(text, patterns, kind):
            candidates.append(
                _validate_fact(
                    fact,
                    text=text,
                    evidence_id=evidence_id,
                    segment=segment,
                    segment_names=segment_names,
                    record_currency=record_currency,
                    record_period=record_period,
                    record_period_start=record_period_start,
                    cutoff=cutoff,
                )
            )
    return candidates


def _collect_facts(text: str, patterns: tuple[re.Pattern, ...], kind: str) -> list[_RawFact]:
    facts: list[_RawFact] = []
    for pattern in patterns:
        for match in pattern.finditer(text):
            raw_value = match.group("value").replace(",", "")
            if kind in _RATE_KINDS:
                value = float(raw_value) / 100.0
                currency = None
            else:
                scale = _SCALE_FACTORS.get(str(match.groupdict().get("scale") or "").lower(), 1.0)
                value = float(raw_value) * scale
                currency = _normalise_currency(match.groupdict().get("currency"))
            fact = _RawFact(kind=kind, value=value, currency=currency, start=match.start(), end=match.end())
            _merge_fact(facts, fact)
    return facts


def _merge_fact(facts: list[_RawFact], fact: _RawFact) -> None:
    for index, existing in enumerate(facts):
        if existing.kind != fact.kind:
            continue
        overlaps = fact.start < existing.end and existing.start < fact.end
        if not overlaps or not math.isclose(existing.value, fact.value, rel_tol=1e-9, abs_tol=1e-9):
            continue
        better_currency = existing.currency is None and fact.currency is not None
        longer_same_currency = existing.currency == fact.currency and (fact.end - fact.start) > (existing.end - existing.start)
        if better_currency or longer_same_currency:
            facts[index] = fact
        return
    facts.append(fact)


def _validate_fact(  # pylint: disable=too-many-arguments
    fact: _RawFact,
    *,
    text: str,
    evidence_id: str,
    segment: str | None,
    segment_names: list[str],
    record_currency: str | None,
    record_period: date | None,
    record_period_start: str | None,
    cutoff: date,
) -> _Candidate:
    period = record_period or _nearest_period(text, fact.start)
    period_explicit = period is not None
    period = period or cutoff
    basis = _detect_basis(text, fact.start, fact.end, fact.kind)
    currency = _normalise_currency(fact.currency or record_currency) if fact.kind in _MONETARY_KINDS else None
    limitations: list[str] = []
    status = "validated"
    reason: str | None = None

    if period_explicit and period > cutoff:
        limitations.append(f"period_end {period.isoformat()} is after as_of {cutoff.isoformat()}; forward-dated values are not historical operating drivers")
        status = "qualitative"
    if not period_explicit:
        limitations.append(f"driver period is not explicitly stated; period_end defaults to as_of {cutoff.isoformat()} and the value is not quantitative")
        status = "qualitative"
    if fact.kind in _STOCK_COUNT_KINDS and basis == "unstated":
        limitations.append("count basis (average vs ending) is not stated; the count cannot be validated for a two-factor path")
        status = "qualitative"
    if segment is None and len(segment_names) > 1:
        limitations.append("driver scope is consolidated/unknown for a multi-segment issuer; segment reconciliation is not possible")
        status = "qualitative"
    if fact.kind in _MONETARY_KINDS and currency is None:
        status = "refused"
        reason = "currency_required"
        limitations.append(f"{fact.kind} requires an explicit currency; a missing currency is not inferred")
    elif fact.kind in _RATE_KINDS and not 0.0 <= fact.value <= 1.0:
        status = "refused"
        reason = "fraction_out_of_range"
        limitations.append(f"{fact.kind} must be a fraction in [0, 1] (percentage form is converted); parsed value {fact.value:.6g} is out of range")
    elif fact.value < 0 or not math.isfinite(fact.value):
        status = "refused"
        reason = "nonnegative_value_required"
        limitations.append(f"{fact.kind} must be finite and nonnegative")

    return _Candidate(
        kind=fact.kind,
        value=None if status == "refused" else fact.value,
        currency=currency,
        segment=segment,
        period_start=record_period_start,
        period_end=period.isoformat(),
        basis=basis,
        evidence_ids={evidence_id},
        status=status,
        limitations=limitations,
        reason=reason,
    )


def _detect_basis(text: str, start: int, end: int, kind: str) -> str:
    window_start = max(0, start - 80)
    window_end = min(len(text), end + 80)
    window = text[window_start:window_end].lower()
    anchor = start - window_start
    if kind in _STOCK_COUNT_KINDS:
        markers: list[tuple[int, str]] = []
        average_at = window.find("average")
        if average_at >= 0:
            markers.append((abs(average_at - anchor), "average"))
        for match in re.finditer(r"ending|period[-\s]?end|year[-\s]?end|as\s+of|at\s+the\s+end|point[-\s]?in[-\s]?time|at\s+\w+\s+\d{1,2},?\s+\d{4}", window):
            markers.append((abs(match.start() - anchor), "point_in_time"))
        return min(markers)[1] if markers else "unstated"
    if kind in {"arpu", "price"}:
        return "average" if "average" in window else "period"
    if kind == "occupancy":
        return "average" if "average" in window else "point_in_time"
    if kind == "take_rate":
        return "annual" if re.search(r"fiscal|full[-\s]?year|annual", window) else "period"
    if kind == "backlog":
        return "point_in_time"
    return "period"


def _normalise_currency(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    upper = text.upper()
    if upper in _CURRENCY_CODES:
        return upper
    if text in _CURRENCY_SYMBOLS:
        return _CURRENCY_SYMBOLS[text]
    return _CURRENCY_SYMBOLS.get(upper)


# --- segments -------------------------------------------------------------------------------


def _normalise_segment_rows(classification, segment_financials) -> tuple[list[dict], float | None]:
    classification = _as_dict(classification)
    raw = segment_financials
    items: list = []
    top_currency = None
    revenue_unit = None
    consolidated = None
    if isinstance(raw, dict):
        top_currency = _normalise_currency(raw.get("currency") or raw.get("reporting_currency"))
        revenue_unit = raw.get("revenue_unit")
        consolidated = _num(raw.get("consolidated_revenue") or raw.get("total_revenue"))
        if isinstance(raw.get("segments"), list):
            items = list(raw["segments"])
        else:
            for name, value in raw.items():
                if name in _SEGMENT_META_KEYS:
                    continue
                if isinstance(value, dict):
                    items.append({"name": name, **value})
                elif isinstance(value, (int, float)) and not isinstance(value, bool):
                    items.append({"name": name, "revenue": float(value)})
    elif isinstance(raw, list):
        items = list(raw)
    if not items:
        items = list(classification.get("segment_classifications") or classification.get("segment_hints") or [])
    rows: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or item.get("segment") or "").strip()
        if not name:
            continue
        rows.append(
            {
                "name": name,
                "revenue": _num(item.get("revenue")),
                "currency": _normalise_currency(item.get("currency") or item.get("reporting_currency")) or top_currency,
                "revenue_unit": item.get("revenue_unit") or revenue_unit,
                "revenue_share": _num(item.get("revenue_share")),
            }
        )
    if consolidated is None and len(rows) == 1:
        consolidated = rows[0]["revenue"]
    return rows, consolidated


def _as_dict(value) -> dict:
    if isinstance(value, dict):
        return value
    for attribute in ("as_dict", "to_dict"):
        method = getattr(value, attribute, None)
        if callable(method):
            return method()
    return {}


def _num(value) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _segment_for_record(text: str, record: dict, metadata: dict, segment_names: list[str]) -> str | None:
    explicit = record.get("segment") if record.get("segment") is not None else metadata.get("segment")
    if explicit is not None:
        name = str(explicit).strip()
        if name.lower() in {"consolidated", "total", "group", "company", "all"}:
            return segment_names[0] if len(segment_names) == 1 else None
        for candidate in segment_names:
            if candidate.lower() == name.lower():
                return candidate
        return name
    if not segment_names:
        return None
    mentioned = [name for name in segment_names if _mentioned(text, name)]
    if mentioned:
        mentioned.sort(key=lambda name: (-len(name), name.lower()))
        longest = mentioned[0]
        tied = [name for name in mentioned if len(name) == len(longest)]
        return tied[0] if len(tied) == 1 else None
    return segment_names[0] if len(segment_names) == 1 else None


def _mentioned(text: str, name: str) -> bool:
    pattern = rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])"
    return bool(re.search(pattern, text, _I))


def _same_segment(left: str | None, right: str | None) -> bool:
    if left is None or right is None:
        return left is None and right is None
    return str(left).strip().lower() == str(right).strip().lower()


# --- finalisation, conflicts and coverage ----------------------------------------------------


def _finalise_candidates(candidates: list[_Candidate]) -> tuple[list[dict], list[dict]]:
    driving = [candidate for candidate in candidates if candidate.value is not None and candidate.status in {"validated", "qualitative"}]
    refused = [candidate for candidate in candidates if candidate.value is None]
    grouped: dict[tuple, list[_Candidate]] = {}
    for candidate in driving:
        key = (candidate.kind, candidate.segment, candidate.period_end, candidate.basis)
        grouped.setdefault(key, []).append(candidate)

    drivers: list[dict] = []
    refusals: list[dict] = []
    for key in sorted(grouped, key=lambda item: (item[0], item[1] or "", item[2], item[3])):
        group = grouped[key]
        numeric_values = [float(candidate.value) for candidate in group if candidate.value is not None]
        distinct_values = {(round(candidate.value, 10) if candidate.value is not None else None, candidate.currency) for candidate in group}
        currencies = {candidate.currency for candidate in group if candidate.currency}
        currencies_conflict = len(currencies) > 1 or (any(candidate.currency is None for candidate in group) and bool(currencies))
        spread = 0.0
        if numeric_values:
            denominator = max(max(abs(value) for value in numeric_values), 1e-12)
            spread = (max(numeric_values) - min(numeric_values)) / denominator
        if spread > CONTRADICTION_TOLERANCE or currencies_conflict:
            driver_id = _driver_id(key, "conflict")
            evidence_ids = sorted({eid for candidate in group for eid in candidate.evidence_ids})
            values_text = ", ".join(sorted({_format_value(candidate.value) for candidate in group if candidate.value is not None}))
            currencies_text = ", ".join(sorted(currencies)) or "unstated"
            limitation = f"contradictory values/currencies for {key[0]} in {key[1] or 'consolidated'} for period {key[2]}: values [{values_text}] currencies [{currencies_text}]; no value is selected"
            drivers.append(
                OperatingDriver(
                    driver_id=driver_id,
                    kind=key[0],
                    segment=key[1],
                    period_start=None,
                    period_end=key[2],
                    value=None,
                    unit=_DRIVER_UNITS[key[0]],
                    currency=next(iter(currencies)) if len(currencies) == 1 else None,
                    basis=key[3],
                    evidence_ids=tuple(evidence_ids),
                    status="refused",
                    limitations=(limitation,),
                ).as_dict()
            )
            refusals.append(
                _refusal(
                    "contradictory_values",
                    limitation,
                    driver_id=driver_id,
                    evidence_ids=evidence_ids,
                    kind=key[0],
                    segment=key[1],
                    period_end=key[2],
                )
            )
            continue
        merged = _merge_group(group)
        if len(distinct_values) > 1:
            merged.limitations.append(f"multiple reported values within {CONTRADICTION_TOLERANCE:.0%} are treated as equivalent; retained the value from the lowest evidence id")
            merged.limitations = _dedupe(merged.limitations)
        drivers.append(_candidate_to_driver(merged).as_dict())

    for candidate in refused:
        driver_id = _driver_id(
            (
                candidate.kind,
                candidate.segment,
                candidate.period_end,
                candidate.basis,
            ),
            f"invalid_{_slug(candidate.reason or 'refused')}",
        )
        drivers.append(
            OperatingDriver(
                driver_id=driver_id,
                kind=candidate.kind,
                segment=candidate.segment,
                period_start=candidate.period_start,
                period_end=candidate.period_end,
                value=None,
                unit=_DRIVER_UNITS[candidate.kind],
                currency=candidate.currency,
                basis=candidate.basis,
                evidence_ids=tuple(sorted(candidate.evidence_ids)),
                status="refused",
                limitations=tuple(candidate.limitations),
            ).as_dict()
        )
        refusals.append(
            _refusal(
                candidate.reason or "invalid_driver",
                "; ".join(candidate.limitations) or "driver could not be validated",
                driver_id=driver_id,
                evidence_ids=sorted(candidate.evidence_ids),
                kind=candidate.kind,
                segment=candidate.segment,
                period_end=candidate.period_end,
            )
        )

    drivers.sort(key=_driver_sort_key)
    return drivers, refusals


def _merge_group(group: list[_Candidate]) -> _Candidate:
    ordered = sorted(group, key=lambda candidate: tuple(sorted(candidate.evidence_ids)))
    merged = _Candidate(
        kind=ordered[0].kind,
        value=ordered[0].value,
        currency=ordered[0].currency,
        segment=ordered[0].segment,
        period_start=next((candidate.period_start for candidate in ordered if candidate.period_start), None),
        period_end=ordered[0].period_end,
        basis=ordered[0].basis,
        evidence_ids={eid for candidate in ordered for eid in candidate.evidence_ids},
        status="validated",
        limitations=[],
    )
    for candidate in ordered:
        merged.evidence_ids.update(candidate.evidence_ids)
        merged.limitations.extend(candidate.limitations)
        if candidate.status == "qualitative" and merged.status == "validated":
            merged.status = "qualitative"
    merged.limitations = _dedupe(merged.limitations)
    return merged


def _candidate_to_driver(candidate: _Candidate) -> OperatingDriver:
    return OperatingDriver(
        driver_id=_driver_id((candidate.kind, candidate.segment, candidate.period_end, candidate.basis), candidate.status),
        kind=candidate.kind,
        segment=candidate.segment,
        period_start=candidate.period_start,
        period_end=candidate.period_end,
        value=candidate.value,
        unit=_DRIVER_UNITS[candidate.kind],
        currency=candidate.currency,
        basis=candidate.basis,
        evidence_ids=tuple(sorted(candidate.evidence_ids)),
        status=candidate.status,
        limitations=tuple(candidate.limitations),
    )


def _driver_sort_key(driver: dict) -> tuple:
    return (
        driver["kind"],
        driver["segment"] or "",
        driver["period_end"],
        driver["basis"],
        driver["status"],
        driver["driver_id"],
    )


def _driver_id(key: tuple, suffix: str) -> str:
    kind, segment, period_end, basis = key
    return f"{kind}:{_slug(segment or 'consolidated')}:{period_end}:{_slug(basis)}:{_slug(suffix)}"


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value).lower()).strip("_") or "na"


def _build_pairs(drivers: list[dict], segment_rows: list[dict], consolidated_revenue: float | None) -> tuple[list[dict], list[dict]]:
    validated = [driver for driver in drivers if driver["status"] == "validated" and driver["value"] is not None]
    grouped: dict[tuple, list[dict]] = {}
    by_segment: dict[str | None, list[dict]] = {}
    for driver in validated:
        grouped.setdefault((driver["segment"], driver["period_end"]), []).append(driver)
        by_segment.setdefault(driver["segment"], []).append(driver)

    pairs: list[dict] = []
    refusals: list[dict] = []
    for segment in sorted(by_segment, key=lambda item: item or ""):
        group = by_segment[segment]
        for volume_kind, price_kind in _PAIR_DEFINITIONS:
            volumes = [driver for driver in group if driver["kind"] == volume_kind]
            prices = [driver for driver in group if driver["kind"] == price_kind]
            if volumes and not prices:
                evidence_ids = sorted({eid for driver in volumes for eid in driver["evidence_ids"]})
                refusals.append(
                    _refusal(
                        "missing_price_factor",
                        f"{volume_kind} drivers exist for {segment or 'consolidated'} but no validated {price_kind} driver is available for the same period",
                        stage="reconciliation",
                        segment=segment,
                        kind=volume_kind,
                        evidence_ids=evidence_ids,
                    )
                )
            elif prices and not volumes:
                evidence_ids = sorted({eid for driver in prices for eid in driver["evidence_ids"]})
                refusals.append(
                    _refusal(
                        "missing_volume_factor",
                        f"{price_kind} drivers exist for {segment or 'consolidated'} but no validated {volume_kind} driver is available for the same period",
                        stage="reconciliation",
                        segment=segment,
                        kind=price_kind,
                        evidence_ids=evidence_ids,
                    )
                )
            elif volumes and prices and not ({driver["period_end"] for driver in volumes} & {driver["period_end"] for driver in prices}):
                evidence_ids = sorted({eid for driver in [*volumes, *prices] for eid in driver["evidence_ids"]})
                refusals.append(
                    _refusal(
                        "factor_period_mismatch",
                        f"{volume_kind} periods {sorted({driver['period_end'] for driver in volumes})} do not overlap {price_kind} periods {sorted({driver['period_end'] for driver in prices})} for {segment or 'consolidated'}",
                        stage="reconciliation",
                        segment=segment,
                        kind=volume_kind,
                        evidence_ids=evidence_ids,
                    )
                )

    for segment, period_end in sorted(grouped, key=lambda item: (item[0] or "", item[1])):
        group = grouped[(segment, period_end)]
        for volume_kind, price_kind in _PAIR_DEFINITIONS:
            volumes = sorted((driver for driver in group if driver["kind"] == volume_kind), key=_driver_preference)
            prices = sorted((driver for driver in group if driver["kind"] == price_kind), key=_driver_preference)
            if not volumes or not prices:
                continue
            volume = volumes[0]
            price = prices[0]
            pair, refusal = _reconcile_pair(volume, price, segment_rows, consolidated_revenue)
            pairs.append(pair)
            if refusal is not None:
                refusals.append(refusal)
    pairs.sort(key=lambda pair: pair["pair_id"])
    return pairs, refusals


def _driver_preference(driver: dict) -> tuple:
    return (_BASIS_RANK.get(driver["basis"], 9), driver["driver_id"])


def _reconcile_pair(volume: dict, price: dict, segment_rows: list[dict], consolidated_revenue: float | None) -> tuple[dict, dict | None]:
    pair_id = f"pair:{volume['kind']}_x_{price['kind']}:{_slug(volume['segment'] or 'consolidated')}:{volume['period_end']}"
    computed = float(volume["value"]) * float(price["value"])
    segment = volume["segment"]
    row = next((row for row in segment_rows if _same_segment(row["name"], segment)), None) if segment is not None else None
    reported = row["revenue"] if row is not None else consolidated_revenue
    currency = price["currency"]
    base = {
        "pair_id": pair_id,
        "volume": volume["driver_id"],
        "price": price["driver_id"],
        "volume_kind": volume["kind"],
        "price_kind": price["kind"],
        "segment": segment,
        "period_end": volume["period_end"],
        "computed_revenue": round(computed, 6),
        "reported_revenue": reported,
        "reported_revenue_absolute": None,
        "revenue_scale": None,
        "reported_revenue_unit": None,
        "difference_pct": None,
        "tolerance": RECONCILIATION_TOLERANCE,
        "reconciled": False,
        "status": "refused",
        "reason": None,
        "currency": currency,
        "evidence_ids": sorted({*volume["evidence_ids"], *price["evidence_ids"]}),
        "volume_value": volume["value"],
        "price_value": price["value"],
        "basis": {"volume": volume["basis"], "price": price["basis"]},
        "limitations": [],
    }
    if row is None and segment is not None:
        base["reason"] = "segment_revenue_unavailable"
        base["limitations"].append(f"segment {segment} has no sourced revenue, so the two-factor product cannot be reconciled")
        return base, _refusal("segment_revenue_unavailable", base["limitations"][0], pair_id=pair_id, evidence_ids=base["evidence_ids"])
    if reported is None or reported <= 0:
        base["reason"] = "reported_revenue_unavailable"
        base["limitations"].append("reported segment/consolidated revenue is unavailable or not positive")
        return base, _refusal("reported_revenue_unavailable", base["limitations"][0], pair_id=pair_id, evidence_ids=base["evidence_ids"])
    if row is not None and row.get("currency") and currency and str(row["currency"]).upper() != str(currency).upper():
        base["reason"] = "currency_mismatch"
        base["limitations"].append(f"driver currency {currency} does not match segment reporting currency {row['currency']}")
        return base, _refusal("currency_mismatch", base["limitations"][0], pair_id=pair_id, evidence_ids=base["evidence_ids"])
    if computed <= 0:
        base["reason"] = "nonpositive_computed_revenue"
        base["limitations"].append("the two-factor product is not positive")
        return base, _refusal("nonpositive_computed_revenue", base["limitations"][0], pair_id=pair_id, evidence_ids=base["evidence_ids"])

    scale, difference = _match_absolute_scale(reported, computed)
    if scale is None:
        base["reason"] = "reconciliation_failed"
        base["limitations"].append(
            f"volume x price = {computed:.6g} does not reconcile to reported revenue {reported:.6g} at 1/1e3/1e6/1e9 scale within {RECONCILIATION_TOLERANCE:.0%} (closest relative difference {difference:.2%})"
        )
        return base, _refusal("reconciliation_failed", base["limitations"][0], pair_id=pair_id, evidence_ids=base["evidence_ids"])

    base.update(
        {
            "reported_revenue_absolute": round(reported * scale, 6),
            "revenue_scale": scale,
            "reported_revenue_unit": _MONETARY_SCALE_LABELS[scale],
            "difference_pct": round(difference, 10),
            "reconciled": True,
            "status": "validated",
        }
    )
    if volume["basis"] == "point_in_time" and price["basis"] in {"period", "average"}:
        base["limitations"].append("pair combines an ending count with a period price/ARPU; reconciliation to reported revenue is the acceptance gate")
    if row is not None and row.get("revenue_unit"):
        base["limitations"].append(f"segment revenue reported in {row['revenue_unit']} units; scale inferred by reconciliation")
    return base, None


def _coverage(segment_rows: list[dict], pairs: list[dict], consolidated_revenue: float | None) -> dict:
    validated_pairs = [pair for pair in pairs if pair["status"] == "validated"]
    multi = len(segment_rows) > 1
    per_segment: list[dict] = []
    for row in segment_rows:
        pair = next((item for item in validated_pairs if _same_segment(item["segment"], row["name"])), None)
        per_segment.append(
            {
                "segment": row["name"],
                "revenue": row["revenue"],
                "currency": row.get("currency"),
                "revenue_share": row.get("revenue_share"),
                "has_validated_pair": pair is not None,
                "pair_id": pair["pair_id"] if pair else None,
                "driver_ids": sorted([driver for item in pairs if _same_segment(item["segment"], row["name"]) for driver in (item["volume"], item["price"])]),
            }
        )
    with_revenue = [row for row in segment_rows if row["revenue"] is not None and row["revenue"] > 0]
    total_revenue = sum(row["revenue"] for row in with_revenue)
    covered_revenue = sum(entry["revenue"] for entry in per_segment if entry["has_validated_pair"] and entry["revenue"] is not None and entry["revenue"] > 0)
    fraction = round(covered_revenue / total_revenue, 10) if total_revenue > 0 else None
    complete = bool(with_revenue) and len(with_revenue) == len(segment_rows) and all(entry["has_validated_pair"] for entry in per_segment if entry["revenue"] is not None and entry["revenue"] > 0)
    remainder = None
    overlapping = False
    if consolidated_revenue is not None and segment_rows:
        if total_revenue > consolidated_revenue * (1.0 + RECONCILIATION_TOLERANCE):
            overlapping = True
            complete = False
        else:
            remainder = max(0.0, consolidated_revenue - total_revenue)
            if multi and consolidated_revenue > 0 and remainder / consolidated_revenue > RECONCILIATION_TOLERANCE:
                complete = False
    if not segment_rows:
        consolidated_pairs = [pair for pair in validated_pairs if pair["segment"] is None]
        complete = bool(consolidated_pairs)
        covered_revenue = sum(pair["reported_revenue_absolute"] for pair in consolidated_pairs)
        total_revenue = consolidated_revenue
        fraction = 1.0 if consolidated_pairs else None
    return {
        "multi_segment": multi,
        "scope": "segment" if segment_rows else ("consolidated" if validated_pairs else "unavailable"),
        "segments": per_segment,
        "total_revenue": total_revenue if segment_rows else consolidated_revenue,
        "covered_revenue": covered_revenue,
        "coverage_fraction": fraction,
        "complete": bool(complete),
        "remainder_revenue": remainder,
        "overlapping_revenue": overlapping,
        "basis": "Coverage is measured on reported segment revenue; a segment is covered only by a reconciled two-factor pair. Company-level forecasts require every revenue-bearing segment to be covered with no unexplained remainder.",
    }


# --- forward path resolution ----------------------------------------------------------------


def _select_pairs(drivers: dict) -> tuple[list[dict], dict | None]:
    pairs = [pair for pair in drivers.get("pairs") or [] if isinstance(pair, dict) and pair.get("status") == "validated" and pair.get("reconciled")]
    if not pairs:
        return [], _refusal("no_reconciled_two_factor_pair", "no volume x price pair reconciled to reported revenue; a quantitative driver forecast is unavailable", stage="coverage")
    coverage = drivers.get("coverage") or {}
    if coverage.get("multi_segment"):
        if not coverage.get("complete"):
            return [], _refusal(
                "incomplete_segment_coverage",
                f"multi-segment revenue coverage is incomplete ({_format_fraction(coverage.get('coverage_fraction'))}); a company-level quantitative path is refused",
                stage="coverage",
            )
        required = sorted(entry["segment"] for entry in coverage.get("segments") or [] if entry.get("revenue") is not None and entry.get("revenue") > 0)
        by_segment: dict[str, list[dict]] = {}
        for pair in pairs:
            segment = pair.get("segment")
            if segment is None:
                return [], _refusal("unscoped_pair_in_multi_segment", "a reconciled pair has no segment scope but the issuer has multiple segments", stage="coverage")
            by_segment.setdefault(str(segment), []).append(pair)
        if sorted(by_segment) != required:
            missing = sorted(set(required) - set(by_segment))
            extra = sorted(set(by_segment) - set(required))
            return [], _refusal("incomplete_segment_coverage", f"reconciled pairs do not cover every revenue-bearing segment; missing={missing} unexpected={extra}", stage="coverage")
        ambiguous = sorted(segment for segment, entries in by_segment.items() if len(entries) > 1)
        if ambiguous:
            return [], _refusal("ambiguous_segment_pair", f"multiple reconciled two-factor pairs exist for segment(s) {ambiguous}", stage="coverage")
        selected = [by_segment[segment][0] for segment in required]
        if len({pair["period_end"] for pair in selected}) > 1:
            return [], _refusal("segment_pair_period_mismatch", "reconciled segment pairs do not share the same period end", stage="coverage")
        return selected, None
    if len(pairs) > 1:
        return [], _refusal(
            "multiple_reconciled_pairs_ambiguous", "multiple reconciled two-factor pairs exist; a single company-level path cannot be selected without double counting", stage="coverage"
        )
    return [pairs[0]], None


def _forward_entries(forward_guidance, kind: str, segment: str | None, segment_count: int) -> list[dict]:
    if not isinstance(forward_guidance, dict):
        return []
    entries: list[dict] = []
    rows = forward_guidance.get("drivers")
    if isinstance(rows, list):
        matched = [row for row in rows if isinstance(row, dict) and str(row.get("kind") or "").lower() == kind and _segment_entry_matches(row, segment, segment_count)]
        yearly = [row for row in matched if row.get("year") is not None and row.get("value") is not None and "values" not in row and "year_values" not in row]
        if yearly:
            year_values = {}
            statuses = set()
            sources = set()
            currencies: set[str] = set()
            evidence_ids: set[str] = set()
            for row in yearly:
                year_values[int(row["year"])] = float(row["value"])
                statuses.add(str(row.get("status") or "").strip().lower())
                sources.add(str(row.get("source") or "").strip())
                currency = _normalise_currency(row.get("currency"))
                if currency:
                    currencies.add(currency)
                evidence_ids.update(str(eid) for eid in row.get("evidence_ids") or [] if str(eid))
            source = "; ".join(sorted(source for source in sources if source))
            entries.append(
                {
                    "status": "validated" if statuses == {"validated"} and source and len(currencies) <= 1 else "invalid",
                    "source": source,
                    "year_values": year_values,
                    "currency": next(iter(currencies), None),
                    "segment": segment,
                    "evidence_ids": sorted(evidence_ids),
                }
            )
        entries.extend(dict(row) for row in matched if row not in yearly)
    container = forward_guidance.get(kind)
    if container is None:
        return entries
    if isinstance(container, dict) and isinstance(container.get("segments"), dict):
        inherited = {key: value for key, value in container.items() if key != "segments"}
        for name, entry in container["segments"].items():
            if not isinstance(entry, dict):
                continue
            if _names_match(name, segment) or (segment is None and segment_count <= 1):
                entries.append({**inherited, **entry, "segment": entry.get("segment") or name})
    elif isinstance(container, dict) and _segment_entry_matches(container, segment, segment_count):
        entries.append(dict(container))
    return entries


def _segment_entry_matches(entry: dict, segment: str | None, segment_count: int) -> bool:
    entry_segment = entry.get("segment")
    if entry_segment is None:
        return segment is None or segment_count <= 1
    return _names_match(entry_segment, segment)


def _names_match(left, right) -> bool:
    if left is None or right is None:
        return left is None and right is None
    return str(left).strip().lower() == str(right).strip().lower()


def _resolve_forward_path(  # pylint: disable=too-many-arguments
    forward_guidance,
    kind: str,
    pair: dict,
    horizon: int,
    start_year: int,
    segment_count: int,
    current_value,
) -> tuple[dict | None, dict | None]:
    entries = _forward_entries(forward_guidance, kind, pair.get("segment"), segment_count)
    factor = "volume" if pair.get("volume_kind") == kind else "price"
    if not entries:
        return None, _refusal(
            "missing_forward_path",
            f"no forward {kind} path is available for segment {pair.get('segment') or 'consolidated'}; historical drivers are not extrapolated",
            stage="forecast",
            pair_id=pair.get("pair_id"),
            factor=factor,
            kind=kind,
            segment=pair.get("segment"),
        )
    if len(entries) > 1:
        return None, _refusal(
            "ambiguous_forward_path", f"multiple forward {kind} paths match segment {pair.get('segment') or 'consolidated'}", stage="forecast", pair_id=pair.get("pair_id"), factor=factor, kind=kind
        )
    entry = entries[0]
    status = str(entry.get("status") or "").strip().lower()
    source = str(entry.get("source") or "").strip()
    if status != "validated" or not source:
        return None, _refusal(
            "forward_path_not_validated",
            f"forward {kind} path must carry status='validated' and a non-empty source (got status={status or 'missing'!r})",
            stage="forecast",
            pair_id=pair.get("pair_id"),
            factor=factor,
            kind=kind,
        )
    try:
        values, problem = _entry_values(entry, horizon, start_year, current_value)
    except (TypeError, ValueError):
        values, problem = None, "forward_path_invalid"
    if values is None:
        return None, _refusal(problem or "forward_path_invalid", f"forward {kind} path could not be resolved", stage="forecast", pair_id=pair.get("pair_id"), factor=factor, kind=kind)
    for value in values:
        if not math.isfinite(value) or value <= 0:
            return None, _refusal(
                "forward_path_nonpositive", f"forward {kind} path contains a nonpositive or non-finite value", stage="forecast", pair_id=pair.get("pair_id"), factor=factor, kind=kind
            )
    currency = _normalise_currency(entry.get("currency"))
    limitations: list[str] = []
    if kind in {"arpu", "price"}:
        base_currency = pair.get("currency")
        if currency is not None and base_currency is not None and currency != base_currency:
            return None, _refusal(
                "forward_path_currency_mismatch",
                f"forward {kind} currency {currency} does not match the validated base driver currency {base_currency}",
                stage="forecast",
                pair_id=pair.get("pair_id"),
                factor=factor,
                kind=kind,
            )
        if currency is None and base_currency is not None:
            currency = base_currency
            limitations.append(f"forward {kind} currency is not restated; inherited from the validated base driver ({base_currency})")
    return {
        "values": values,
        "source": source,
        "currency": currency,
        "evidence_ids": sorted({str(eid) for eid in entry.get("evidence_ids") or [] if str(eid)}),
        "limitations": limitations,
    }, None


def _entry_values(entry: dict, horizon: int, start_year: int, current_value) -> tuple[list[float] | None, str | None]:
    if isinstance(entry.get("year_values"), dict):
        mapping = entry["year_values"]
        values = []
        for offset in range(horizon):
            year = start_year + offset
            raw = mapping.get(year, mapping.get(str(year)))
            if raw is None:
                return None, "forward_path_missing_year"
            values.append(float(raw))
        return values, None
    if isinstance(entry.get("values"), list):
        raw = entry["values"]
        if not raw:
            return None, "forward_path_values_empty"
        entry_start = int(entry.get("start_year") or start_year)
        if entry_start > start_year:
            return None, "forward_path_starts_after_forecast_year_1"
        offset = start_year - entry_start
        if len(raw) < offset + horizon:
            return None, "forward_path_too_short"
        return [float(value) for value in raw[offset : offset + horizon]], None
    if isinstance(entry.get("growth_rates"), list):
        base = _num(entry.get("base_value"))
        if base is None:
            base = _num(current_value)
        if base is None or base <= 0:
            return None, "forward_base_value_unavailable"
        rates = entry["growth_rates"]
        if len(rates) < horizon:
            return None, "forward_path_too_short"
        path = []
        value = base
        for rate in rates[:horizon]:
            rate_value = float(rate)
            if rate_value <= -1:
                return None, "forward_growth_rate_invalid"
            value *= 1.0 + rate_value
            path.append(value)
        return path, None
    if entry.get("value") is not None:
        value = float(entry["value"])
        return [value] * horizon, None
    return None, "forward_path_values_missing"


def _forecast_basis(resolved: list[dict], start_year: int) -> list[dict]:
    rows = []
    horizon = len(resolved[0]["volume"]["values"])
    for offset in range(horizon):
        year = start_year + offset
        segments = []
        for row in resolved:
            pair = row["pair"]
            segments.append(
                {
                    "segment": pair.get("segment"),
                    "volume": row["volume"]["values"][offset],
                    "price": row["price"]["values"][offset],
                    "volume_source": row["volume"]["source"],
                    "price_source": row["price"]["source"],
                    "pair_id": pair["pair_id"],
                }
            )
        if len(resolved) == 1:
            entry = segments[0]
            rows.append(
                {
                    "year": year,
                    "volume": entry["volume"],
                    "price": entry["price"],
                    "source": f"volume: {entry['volume_source']}; price: {entry['price_source']}; pair: {entry['pair_id']}",
                    "volume_driver": resolved[0]["pair"]["volume"],
                    "price_driver": resolved[0]["pair"]["price"],
                }
            )
        else:
            rows.append(
                {
                    "year": year,
                    "volume": None,
                    "price": None,
                    "source": "; ".join(f"{entry['segment']}: volume={entry['volume_source']}, price={entry['price_source']}" for entry in segments),
                    "segments": segments,
                }
            )
    return rows


# --- history and helpers --------------------------------------------------------------------


def _latest_history_revenue(history: list[dict]) -> tuple[date, float] | None:
    best: tuple[date, float] | None = None
    for row in history or []:
        if not isinstance(row, dict):
            continue
        period = _period_from_value(row.get("period_end") or row.get("period") or row.get("as_of"))
        metrics = row.get("metrics") if isinstance(row.get("metrics"), dict) else {}
        revenue = _num(row.get("revenue"))
        if revenue is None:
            revenue = _num(metrics.get("revenue"))
        if period is None or revenue is None:
            continue
        if best is None or period > best[0]:
            best = (period, revenue)
    return best


def _match_absolute_scale(reported: float, target: float) -> tuple[float | None, float]:
    candidates: list[tuple[float, float]] = []
    for scale in _MONETARY_SCALES:
        absolute = float(reported) * scale
        if absolute <= 0:
            continue
        candidates.append((abs(absolute / float(target) - 1.0), scale))
    if not candidates:
        return None, math.inf
    within = sorted((item for item in candidates if item[0] <= RECONCILIATION_TOLERANCE), key=lambda item: (item[0], item[1]))
    if within:
        return within[0][1], within[0][0]
    return None, min(candidates, key=lambda item: item[0])[0]


def _unavailable_forecast(refusals: list[dict], limitations: list[str]) -> dict:
    return {
        "available": False,
        "revenue_growth": [],
        "basis": [],
        "refusals": refusals,
        "limitations": _dedupe(limitations),
        "pair_id": None,
        "pair_ids": [],
        "segment": None,
        "segments": None,
        "base_revenue": None,
        "base_year": None,
        "currency": None,
        "evidence_ids": [],
    }


def _refusal(reason: str, detail: str | None = None, *, stage: str | None = None, **extra) -> dict:
    payload = {"stage": stage or ("reconciliation" if extra.get("pair_id") else "extraction"), "reason": reason, "detail": detail}
    payload.update({key: value for key, value in extra.items() if value is not None})
    return payload


def _sorted_refusals(refusals: list[dict]) -> list[dict]:
    return sorted(refusals, key=lambda item: (str(item.get("stage") or ""), str(item.get("reason") or ""), str(item.get("pair_id") or item.get("driver_id") or "")))


def _dedupe(items: list[str]) -> list[str]:
    return list(dict.fromkeys(str(item) for item in items if item))


def _format_fraction(value) -> str:
    return "n/a" if value is None else f"{float(value):.1%}"


def _format_value(value) -> str:
    return "n/a" if value is None else f"{float(value):.10g}"


__all__ = [
    "OperatingDriver",
    "apply_driver_forecast",
    "extract_operating_drivers",
    "propose_driver_forecast",
]
