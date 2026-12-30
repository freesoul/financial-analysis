"""Milestone 7.2G-R9 / 7.3.6 WP-B1 — business-specific operating drivers and forecasts.

This module extracts deterministic operating drivers from evidence text: revenue and
segment-revenue levels (streaming/subscription/service), revenue/volume/price growth,
FX-neutral growth and the implied FX effect, operating/gross margin and margin change,
subscribers/members/customers, ARPU/ARM, units/volume, price (including realized price
per barrel/boe), occupancy/load factor, store/restaurant count, comparable/same-store
sales, ARR/RPO/deferred revenue, net retention and sales efficiency, content
spend/additions/amortization/commitments, airline ASM/RPM/yield/RASM/CASM/fuel and
fleet/labor costs, energy production/reserves/lifting/refining/capex, semi installed
base/order intake/backlog/shipments/customer concentration/capacity/service revenue,
bank NIM/loans/deposits/credit provisions/CET1/tangible book value/ROTE, and REIT
FFO/AFFO/same-property NOI/occupancy/rent escalators/lease term/tenant
concentration/debt maturity/maintenance capex. It validates them and derives forward
revenue-growth/operating-margin paths from (in preference order) a complete reconciled
two-factor forward path, validated forward growth or structured management guidance
(legacy flat entries, ``by_metric``/``forward_guidance``/``commitments``), or a damped
same-definition historical driver trend. It is pure and offline: no AI, network access
or hidden assumptions.

Design rules
------------
* A two-factor path (``subscribers x ARPU``, ``members x ARM``, ``customers x ARPU``,
  ``units x price`` or ``volume x price``) is quantitative only when both factors are
  individually validated, unit/currency consistent, belong to the same segment and
  period, and their product reconciles to reported segment revenue within
  :data:`RECONCILIATION_TOLERANCE` (5%). Otherwise the pair is refused.
* Non-pair drivers (revenue level, growth, FX-neutral growth, margins, ARR/RPO, NIM, ...)
  are captured even when no volume/price pair exists. A numeric value is ``validated``
  only when it has a parseable period and unit; a value lacking an explicit period (or a
  count basis) is ``partial``/``qualitative``; a value that cannot be trusted is
  ``refused``. One-sided bounds carry ``low``/``high`` and are only ``partial``.
  Ambiguous acronyms (ASM/RPM/RASM/CASM/FFO/NRR/ROTE/...) require an economic-context
  phrase or a currency/scale/period anchor in the same match, so a bare ticker-like
  token never becomes a KPI.
* Definition/basis changes are explicit: ``accounting_basis`` (``gaap``/``adjusted``/
  explicit ``reported``) and ``currency_basis`` (``reported``/``constant_currency``)
  are grouping keys, so GAAP and adjusted (non-GAAP) values for the same kind/period
  are retained separately (never merged or trended across definitions) and extraction
  limitations disclose when both bases coexist. Adjusted-basis observations (except
  inherently adjusted kinds such as AFFO) are downgraded to ``partial``.
* Missing values never become zero: absent data is represented by ``None`` with a
  ``refused``/``qualitative`` status and an explicit refusal/limitation. When no numeric
  driver is found the refusal/limitation list names the vocabulary that was searched.
* Historical drivers alone never justify a forward volume/price path. The two-factor
  forecast is available only when a validated forward path is supplied for **both**
  factors. A growth-based path is allowed only when forward guidance supplies a
  validated growth basis (``revenue_growth``, ``fx_neutral_growth`` optionally plus a
  validated ``fx`` effect, a structured-guidance revenue level/growth/margin, weighted
  segment revenue growth, or a KPI-growth combination); forward volume/price values
  are never fabricated. As a last resort a single validated driver trend (same
  definition, >=2 comparable annual periods) may inform revenue growth / operating
  margin through an explicitly damped, bounded path labelled ``driver_trend`` with
  low confidence — never an undamped extrapolation.
* Multi-segment forecasts require complete, non-overlapping segment revenue coverage;
  partial coverage refuses the company-level quantitative path.
* Monetary values are normalised to a single canonical unit (millions) via
  ``normalized_value``/``normalized_unit``; the original ``value``/``unit`` and the
  ``value_scale``/``value_scale_source`` used are retained. A scale is only treated as
  explicit when a scale word is present next to the value or in its unit/column context;
  an absolute monetary level with no such context is ``assumed`` unscaled, downgraded to
  ``partial`` and carries the limitation "scale not explicit; normalized to millions
  assuming unscaled input". Per-unit monetary rates (ARPU/ARM/price) are dimensioned in
  currency per unit and are not scale-ambiguous for cross-record aggregation.
* Absolute monetary levels (plain revenue/income line items, including streaming /
  subscription / service revenue breakdowns) are ``financial_observation`` records, not
  operating KPIs. Only operating KPIs count towards ``driver_count``; the ``counts``
  block reports both categories explicitly.
* Output ordering and ids are deterministic and independent of evidence order. Issuer
  identity is never used as an economic input.

Public API
----------
:class:`OperatingDriver`
:func:`extract_operating_drivers`
:func:`propose_driver_forecast`
:func:`apply_driver_forecast`
:func:`build_business_driver_assessment`
"""
# ruff: noqa: E501

from __future__ import annotations

import copy
import itertools
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime

from ..coercion import median
from ..coercion import parse_date as _parse_iso_date
from ..coercion import to_float as _num
from ..resources import data_json
from .evidence_scope import subject_evidence
from .support import dedupe

RECONCILIATION_TOLERANCE = 0.05
CONTRADICTION_TOLERANCE = 0.01

_MONETARY_SCALES = (1.0, 1e3, 1e6, 1e9)
_MONETARY_SCALE_LABELS = {1.0: "absolute", 1e3: "thousand", 1e6: "million", 1e9: "billion"}
# Driver kind -> unit, plus guidance/segment alias maps. Pure data lives in
# data/analysis/operating_driver_units.json.
_OPERATING_DRIVER_DATA = data_json("analysis/operating_driver_units.json")
_DRIVER_UNITS = _OPERATING_DRIVER_DATA["driver_units"]
DRIVER_KINDS = frozenset(_DRIVER_UNITS)
_SCALE_FACTORS = _OPERATING_DRIVER_DATA["scale_factors"]
_CURRENCY_SYMBOLS = _OPERATING_DRIVER_DATA["currency_symbols"]
_CURRENCY_CODES = frozenset(_OPERATING_DRIVER_DATA["currency_codes"])
_STOCK_COUNT_KINDS = frozenset(_OPERATING_DRIVER_DATA["stock_count_kinds"])
_MONETARY_KINDS = frozenset(_OPERATING_DRIVER_DATA["monetary_kinds"])
# Absolute monetary levels are subject to table scale conventions (thousands/millions);
# per-unit monetary rates are already dimensioned in currency per subscriber/unit/barrel.
_LEVEL_MONETARY_KINDS = frozenset(_OPERATING_DRIVER_DATA["level_monetary_kinds"])
# Revenue-form levels (incl. segment revenue breakdowns) are statement observations,
# mirroring the pre-existing treatment of plain ``revenue``.
_FINANCIAL_OBSERVATION_KINDS = frozenset(_OPERATING_DRIVER_DATA["financial_observation_kinds"])
_NORMALIZATION_SCALE_UNIT = "millions"
_NORMALIZATION_LIMITATION = "scale not explicit; normalized to millions assuming unscaled input"
_RATE_KINDS = frozenset(_OPERATING_DRIVER_DATA["rate_kinds"])
# Ratios that are legitimately outside [-1, 1] (e.g. 115% net retention = 1.15).
_RATIO_KINDS = frozenset(_OPERATING_DRIVER_DATA["ratio_kinds"])
_BPS_KINDS = frozenset(_OPERATING_DRIVER_DATA["bps_kinds"])
_NONNEGATIVE_RATE_KINDS = frozenset(_OPERATING_DRIVER_DATA["nonnegative_rate_kinds"])
# Kinds whose definition is inherently adjusted/non-GAAP: an "adjusted" marker is
# expected and does not downgrade them (it is still disclosed via accounting_basis).
_INHERENTLY_ADJUSTED_KINDS = frozenset(_OPERATING_DRIVER_DATA["inherently_adjusted_kinds"])
_LEGACY_KINDS = frozenset(_OPERATING_DRIVER_DATA["legacy_kinds"])
_STATUS_RANK = _OPERATING_DRIVER_DATA["status_rank"]
_NEGATIVE_DIRECTIONS = frozenset(_OPERATING_DRIVER_DATA["negative_directions"])
_PAIR_DEFINITIONS = tuple(tuple(pair) for pair in _OPERATING_DRIVER_DATA["pair_definitions"])
# Specific revenue/cost kinds whose overlap suppresses the plain/generic kind capture
# of the same figure (e.g. "streaming revenue of $5bn" is not also plain revenue).
_SUPPRESSES_KINDS = {kind: frozenset(values) for kind, values in _OPERATING_DRIVER_DATA["suppresses_kinds"].items()}
_BASIS_RANK = _OPERATING_DRIVER_DATA["basis_rank"]
_SEGMENT_META_KEYS = frozenset(_OPERATING_DRIVER_DATA["segment_meta_keys"])

_I = re.IGNORECASE
_PATTERN_TOKENS = _OPERATING_DRIVER_DATA["pattern_tokens"]
_PATTERN_TOKEN_ORDER = tuple(sorted(_PATTERN_TOKENS, key=lambda name: -len(_PATTERN_TOKENS[name])))


def _compile_pattern(template: str) -> re.Pattern:
    pattern = template
    for name in _PATTERN_TOKEN_ORDER:
        pattern = pattern.replace("{{" + name + "}}", _PATTERN_TOKENS[name])
    return re.compile(pattern, _I)


_SCALE_CONTEXT_PATTERNS = tuple(_compile_pattern(pattern) for pattern in _OPERATING_DRIVER_DATA["scale_context_patterns"])
_RECORD_SCALE_TOKEN = re.compile(r"\b(trillions?|billions?|millions?|thousands?|bn|mn)\b", _I)
_PERIOD_PATTERNS = tuple(_compile_pattern(pattern) for pattern in _OPERATING_DRIVER_DATA["period_patterns"])
_YEAR_ONLY_PATTERN = re.compile(r"\b(?P<year>20\d{2})\b")

# --- 7.3.6 generic vocabulary -------------------------------------------------------------
# Each pattern carries exactly one ``value`` group (plus optional currency/scale/direction).
# Money patterns require a currency token; count patterns require a scale word, a unit word
# or a spelled-out unit phrase; rate patterns require a percent token. Acronym-only patterns
# additionally require an economic-context term in the surrounding window (see _PATTERN_GROUPS).


_PATTERN_GROUPS = tuple(
    (
        row["kind"],
        tuple(_compile_pattern(pattern) for pattern in row["patterns"]),
        tuple(row["context_terms"]) if row["context_terms"] is not None else None,
    )
    for row in _OPERATING_DRIVER_DATA["pattern_groups"]
)
_SEARCHED_VOCABULARY = _OPERATING_DRIVER_DATA["searched_vocabulary"]


@dataclass(frozen=True)
class OperatingDriver:
    """One validated, partial, qualitative or refused operating driver with provenance."""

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
    low: float | None = None
    high: float | None = None
    bound: str | None = None
    category: str = "operating_kpi"
    value_scale: float | None = None
    value_scale_source: str | None = None
    value_scale_text: str | None = None
    normalized_value: float | None = None
    normalized_unit: str | None = None
    period_type: str | None = None
    currency_basis: str | None = None
    accounting_basis: str | None = None

    def as_dict(self) -> dict:
        return {
            "driver_id": self.driver_id,
            "kind": self.kind,
            "segment": self.segment,
            "period_start": self.period_start,
            "period_end": self.period_end,
            "value": self.value,
            "low": self.low,
            "high": self.high,
            "bound": self.bound,
            "unit": self.unit,
            "currency": self.currency,
            "basis": self.basis,
            "category": self.category,
            "value_scale": self.value_scale,
            "value_scale_source": self.value_scale_source,
            "value_scale_text": self.value_scale_text,
            "normalized_value": self.normalized_value,
            "normalized_unit": self.normalized_unit,
            "period_type": self.period_type,
            "currency_basis": self.currency_basis,
            "accounting_basis": self.accounting_basis,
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
    unit: str | None = None
    low: float | None = None
    high: float | None = None
    bound: str | None = None
    category: str = "operating_kpi"
    value_scale: float | None = None
    value_scale_source: str | None = None
    value_scale_text: str | None = None
    normalized_value: float | None = None
    normalized_unit: str | None = None
    period_type: str | None = None
    currency_basis: str | None = None
    accounting_basis: str | None = None


@dataclass(frozen=True)
class _RawFact:
    kind: str
    value: float
    currency: str | None
    start: int
    end: int
    unit: str | None = None
    scale: float | None = None
    scale_source: str | None = None
    scale_text: str | None = None


# --- public extraction --------------------------------------------------------------------


def extract_operating_drivers(*, classification: dict, segment_financials: dict, evidence: list[dict], as_of, subject_id: str | None = None) -> dict:
    """Extract and validate business-specific operating drivers from evidence.

    ``classification`` is the classification payload (``segment_classifications`` is used as a
    fallback when ``segment_financials`` carries no segments). ``segment_financials`` may be a
    ``{"segments": [...]}`` payload, a ``{name: {"revenue": ...}}`` mapping, a plain list of
    segment rows, or ``{"consolidated_revenue": ...}``. ``evidence`` records are dictionaries
    with ``evidence_id`` and ``text``; ``published_at``/``available_at`` records after ``as_of``
    are ignored. ``as_of`` may be a ``date``, ``datetime`` or ISO date string.

    Returns::

        {
          "available": bool,            # any validated OR partial operating KPI driver
          "driver_count": int,          # validated + partial operating KPI records (excludes financial observations)
          "counts": {financial_observations, operating_kpis, drivers, economic_drivers,
                     reconciled_identities, quantified_dependencies, drivers_affecting_forecasts},
          "discovered_kinds": [str],    # sorted non-refused driver kinds
          "drivers": [OperatingDriver.as_dict()],
          "pairs": [{pair_id, volume, price, volume_kind, price_kind, segment, period_end,
                     period_type, computed_revenue, reported_revenue, reported_revenue_absolute,
                     revenue_scale, reported_revenue_unit, difference_pct, tolerance,
                     reconciled, status, reason, currency, evidence_ids, basis, limitations}],
          "coverage": {multi_segment, scope, segments, total_revenue, covered_revenue,
                       coverage_fraction, complete, remainder_revenue, basis},
          "refusals": [{stage, reason, detail, driver_id?, pair_id?, evidence_ids}],
          "limitations": [str],
          "provenance": {...},
        }

    A driver record carries ``kind``, ``value`` (``None`` when refused), ``low``/``high``/``bound``
    for one-sided figures, ``unit``, ``currency``, ``period_start``/``period_end``, ``basis``,
    ``evidence_ids`` and a ``status`` of ``validated`` (numeric value with explicit period and
    unit), ``partial`` (numeric value with an incomplete period/basis, an assumed monetary scale
    or a one-sided bound), ``qualitative`` (recognised signal without a usable numeric value) or
    ``refused``.

    Monetary records additionally carry ``category`` (``operating_kpi`` or
    ``financial_observation``), ``value_scale`` (the factor applied to the parsed number),
    ``value_scale_source`` (``explicit_word`` when a scale word/unit column states it, otherwise
    ``assumed``), ``value_scale_text`` (the scale token), ``normalized_value``/``normalized_unit``
    (canonical millions for monetary kinds, the driver's own unit otherwise), ``period_type``
    (annual/quarterly/year_to_date/monthly when derivable), ``currency_basis``
    (``reported``/``constant_currency``) and ``accounting_basis`` (``gaap``/``adjusted``/
    explicit ``reported``/``None`` when unstated). Consumers must use ``normalized_value``
    when combining monetary drivers from different records, and must never merge or trend
    drivers across different ``accounting_basis``/``currency_basis`` definitions.

    A pair is quantitative (``status="validated"``, ``reconciled=True``) only when the
    product of both factors matches reported segment revenue within
    :data:`RECONCILIATION_TOLERANCE`; otherwise it is returned as ``refused`` with a reason.
    """
    cutoff = _as_date(as_of)
    segment_rows, consolidated_revenue = _normalise_segment_rows(classification, segment_financials)
    segment_names = [row["name"] for row in segment_rows]
    raw_evidence = list(evidence or [])
    owned_evidence = subject_evidence(raw_evidence, subject_id=subject_id)
    excluded_by_owner = len(raw_evidence) - len(owned_evidence)
    usable_evidence = _usable_evidence(owned_evidence, cutoff)
    candidates: list[_Candidate] = []
    for evidence_id, record in usable_evidence:
        candidates.extend(_candidates_from_record(evidence_id, record, cutoff, segment_names))
    candidates.extend(_derive_fx_candidates(candidates))

    drivers, conflict_refusals = _finalise_candidates(candidates)
    pairs, pair_refusals = _build_pairs(drivers, segment_rows, consolidated_revenue)
    coverage = _coverage(segment_rows, pairs, consolidated_revenue)

    validated_or_partial = [driver for driver in drivers if driver["status"] in {"validated", "partial"}]
    counts = _extraction_counts(drivers, pairs)
    driver_count = counts["drivers"]
    discovered_kinds = sorted({driver["kind"] for driver in drivers if driver["status"] != "refused"})

    limitations: list[str] = []
    if not candidates:
        limitations.append(f"no operating-driver vocabulary was found in the usable evidence; searched {_SEARCHED_VOCABULARY}")
    if not segment_rows:
        limitations.append("segment financials are unavailable; segment-level reconciliation and multi-segment coverage cannot be assessed")
    if segment_names and not any(pair["reconciled"] for pair in pairs):
        limitations.append("no two-factor pair reconciles to reported segment revenue within the 5% tolerance")
    if coverage["multi_segment"] and not coverage["complete"]:
        limitations.append(f"multi-segment revenue coverage is incomplete ({_format_fraction(coverage['coverage_fraction'])}); a company-level quantitative driver path is refused")
    if any(driver["status"] == "qualitative" for driver in drivers):
        limitations.append("some parsed drivers are qualitative (period/basis/scope not explicit) and are excluded from quantitative reconciliation")
    if any(driver["status"] == "partial" for driver in drivers):
        limitations.append("some parsed drivers are partial (period/basis/scale not explicit or one-sided); they are captured as operating signals but excluded from two-factor reconciliation")
    limitations.extend(_definition_change_limitations(drivers))
    if validated_or_partial and not driver_count:
        limitations.append(f"{counts['financial_observations']} financial observation(s) were captured but they are statement line items, not operating-model discoveries; driver_count excludes them")
    for pair in pairs:
        limitations.extend(pair["limitations"])

    refusals = [*conflict_refusals, *pair_refusals]
    if excluded_by_owner:
        limitations.append(
            f"{excluded_by_owner} non-subject evidence record(s) (peer/macro/benchmark/external) were excluded from operating-metric extraction; only subject-owned observations may become company metrics"
        )
    if driver_count == 0:
        observation_note = f"; {counts['financial_observations']} financial observation(s) were classified separately" if counts["financial_observations"] else ""
        detail = (
            f"no numeric operating KPI with a parseable period and unit reached validated/partial status across "
            f"{len(usable_evidence)} usable evidence record(s){observation_note}; searched {_SEARCHED_VOCABULARY}"
        )
        refusals.append(_refusal("no_numeric_operating_driver", detail, stage="extraction"))
        limitations.append(detail)

    return {
        "available": driver_count > 0,
        "driver_count": driver_count,
        "counts": counts,
        "discovered_kinds": discovered_kinds,
        "drivers": drivers,
        "pairs": pairs,
        "coverage": coverage,
        "refusals": _sorted_refusals(refusals),
        "limitations": dedupe(limitations),
        "provenance": {
            "as_of": cutoff.isoformat(),
            "extraction": "deterministic_regex_vocabulary",
            "vocabulary": sorted(_DRIVER_UNITS),
            "reconciliation_tolerance": RECONCILIATION_TOLERANCE,
            "contradiction_tolerance": CONTRADICTION_TOLERANCE,
            "evidence_count": len(usable_evidence),
            "evidence_excluded_by_ownership": excluded_by_owner,
            "subject_id": (str(subject_id).lower() if subject_id else None),
            "segment_count": len(segment_rows),
            "consolidated_revenue": consolidated_revenue,
            "consolidated_revenue_source": "explicit" if isinstance(segment_financials, dict) and segment_financials.get("consolidated_revenue") is not None else "sum_of_segments_or_single_segment",
        },
    }


def _candidate_from_extracted_fact(fact, *, evidence_by_id: dict, cutoff: date, segment_names: list[str]) -> tuple[_Candidate | None, str | None]:
    """Build one validator candidate from a verified extracted fact (exact-quote binding).

    The printed number, scale word, currency, fiscal period and segment are all taken
    from the fact's exact ``quote`` (the narrow support envelope); conversion mirrors
    :func:`_collect_facts` (percent -> fraction, bps -> fraction, scale word -> factor)
    and validation mirrors :func:`_validate_fact`, so an extracted fact is held to
    exactly the same rules as deterministic extraction. Returns ``(candidate, None)``
    or ``(None, reason)`` — never a partially-bound candidate.
    """
    if not isinstance(fact, dict):
        return None, "malformed_fact"
    kind = str(fact.get("kind") or fact.get("metric") or "").strip()
    if kind not in _DRIVER_UNITS:
        return None, "unsupported_driver_kind"
    quote = str(fact.get("quote") or fact.get("text") or "")
    if not quote.strip():
        return None, "missing_exact_quote"
    evidence_id = str(fact.get("evidence_id") or "")
    record = evidence_by_id.get(evidence_id) if isinstance(evidence_by_id, dict) else None
    record = record if isinstance(record, dict) else {}
    metadata = record.get("metadata") if isinstance(record.get("metadata"), dict) else {}
    bound_raw = str(fact.get("bound") or "").strip().casefold()
    bound = {"min": "min", "at_least": "min", "max": "max", "at_most": "max"}.get(bound_raw)
    raw_value = fact.get("value", fact.get("amount"))
    if raw_value is None and bound is not None:
        raw_value = fact.get("low") if bound == "min" else fact.get("high")
    if raw_value is None and fact.get("low") is not None and fact.get("high") is not None:
        return None, "driver_range_requires_guidance_extraction"
    if isinstance(raw_value, bool) or not isinstance(raw_value, (int, float)):
        return None, "invalid_value"
    printed = abs(float(raw_value))
    token = None
    for match in re.finditer(r"-?\d[\d,]*(?:\.\d+)?", quote):
        if abs(float(match.group(0).replace(",", "")) - printed) <= max(1e-9, printed * 1e-9):
            token = match
            break
    if token is None:
        return None, "invented_value_not_in_quote"
    start, end = token.start(), token.end()
    scale: float | None = None
    scale_source: str | None = None
    scale_text: str | None = None
    if kind in _BPS_KINDS:
        value = printed / 10000.0
    elif kind in _RATE_KINDS:
        value = printed / 100.0
    elif kind in _RATIO_KINDS:
        window = quote[max(0, start - 30) : min(len(quote), end + 30)].lower()
        value = printed / 100.0 if ("%" in window or "percent" in window) else printed
    else:
        after = quote[end : end + 48]
        scale_match = re.search(r"\b(trillions?|billions?|millions?|thousands?|bn|mn)\b", after, _I)
        scale_word = scale_match.group(1).lower().rstrip("s") if scale_match else None
        if scale_word is None:
            unit_token = str(fact.get("unit") or "").strip().casefold()
            if unit_token in _SCALE_FACTORS and re.search(rf"\b{re.escape(unit_token)}\b", after, _I):
                scale_word = unit_token
        if scale_word:
            scale = _SCALE_FACTORS[scale_word]
            scale_source = "explicit_word"
            scale_text = scale_word
        else:
            oil_scale = _oil_abbreviation_scale(token.group(0)) if kind in {"volume", "reserves"} else None
            if oil_scale is not None:
                scale, scale_text = oil_scale
                scale_source = "explicit_word"
            else:
                context = _scale_from_context(quote, start, end) or _scale_from_record(record, metadata)
                if context is not None:
                    scale, scale_text = context
                    scale_source = "explicit_word"
                elif kind in _MONETARY_KINDS:
                    scale = 1.0
                    scale_source = "assumed"
        value = printed * scale if scale is not None else printed
    if token.group(0).startswith("-") or float(raw_value) < 0:
        value = -abs(value)
    currency = _normalise_currency(fact.get("currency") or record.get("currency") or metadata.get("currency"))
    segment, consolidated_explicit = _segment_scope_for_record(quote, {"segment": fact.get("segment")}, {}, segment_names)
    candidate = _validate_fact(
        _RawFact(kind=kind, value=value, currency=currency, start=start, end=end, unit=_unit_for_fact(kind, quote, start, end), scale=scale, scale_source=scale_source, scale_text=scale_text),
        text=quote,
        evidence_id=evidence_id,
        segment=segment,
        segment_names=segment_names,
        record_currency=_normalise_currency(record.get("currency") or metadata.get("currency")),
        record_period=_period_from_value(fact.get("period") or fact.get("period_end")),
        record_period_start=None,
        cutoff=cutoff,
        consolidated_explicit=consolidated_explicit,
    )
    if candidate.status == "refused":
        return None, candidate.reason or "driver_refused"
    return candidate, None


def merge_extracted_driver_facts(existing_payload, facts, *, classification=None, segment_financials=None, evidence_by_id=None, as_of, subject_id=None) -> dict:
    """Merge verified extracted driver facts into a deterministic drivers payload.

    Each fact is re-validated through the same candidate validator as deterministic
    extraction (:func:`_validate_fact` over the fact's exact quote), so period/unit/
    currency/basis/scale rules, status downgrades and range checks are identical.
    Deterministic rows are preserved verbatim: a fact matching an existing driver
    (same kind/segment/period/basis/unit/period_type/currency_basis/accounting_basis)
    only corroborates it (evidence ids merged, value within
    :data:`CONTRADICTION_TOLERANCE`) or is recorded as a conflict refusal without
    overwriting it; a fact with no existing key appends a new driver row stamped
    ``extraction_source="validated_ai_extraction"``. Pairs, coverage and counts are
    rebuilt through the existing builders. The merged payload is stamped
    comparator-only (``provenance.ai_extraction.forecast_adoption`` is ``False``):
    callers must not feed AI-sourced rows to forecast adoption.
    """
    cutoff = _as_date(as_of)
    base = copy.deepcopy(existing_payload) if isinstance(existing_payload, dict) else {}
    drivers: list[dict] = [dict(row) for row in base.get("drivers") or [] if isinstance(row, dict)]
    segment_rows, consolidated_revenue = _normalise_segment_rows(classification or {}, segment_financials or {})
    segment_names = [row["name"] for row in segment_rows]
    by_id: dict[str, dict] = {}
    for key, row in (evidence_by_id or {}).items():
        if isinstance(row, dict):
            by_id[str(key)] = row
    for row in by_id.values():
        if row.get("evidence_id"):
            by_id.setdefault(str(row["evidence_id"]), row)
    accepted: list[dict] = []
    new_drivers: list[dict] = []
    conflicts: list[dict] = []
    limitations: list[str] = [str(item) for item in base.get("limitations") or [] if item]
    for fact in facts or []:
        candidate, reason = _candidate_from_extracted_fact(fact, evidence_by_id=by_id, cutoff=cutoff, segment_names=segment_names)
        fact_evidence_id = str(fact.get("evidence_id") or "") if isinstance(fact, dict) else ""
        if candidate is None:
            conflicts.append(
                _refusal(
                    "ai_extraction_fact_refused",
                    f"extracted driver fact refused by the operating-driver validator: {reason}",
                    stage="extraction",
                    evidence_ids=[fact_evidence_id] if fact_evidence_id else None,
                    kind=str(fact.get("kind") or fact.get("metric") or "") if isinstance(fact, dict) else None,
                )
            )
            continue
        driver = _candidate_to_driver(candidate).as_dict()
        driver["extraction_source"] = "validated_ai_extraction"
        driver["limitations"] = [
            *(driver.get("limitations") or []),
            "validated AI extraction from subject-owned primary evidence (exact quote); evidence-backed comparator/observation only — not adopted as a forecast input",
        ]
        key = (driver["kind"], driver.get("segment"), driver.get("period_end"), driver.get("basis"), driver.get("unit"), driver.get("period_type") or "", driver.get("currency_basis") or "", driver.get("accounting_basis") or "")
        existing = next(
            (
                row
                for row in drivers
                if (row["kind"], row.get("segment"), row.get("period_end"), row.get("basis"), row.get("unit"), row.get("period_type") or "", row.get("currency_basis") or "", row.get("accounting_basis") or "") == key
            ),
            None,
        )
        if existing is not None:
            existing_value, new_value = existing.get("value"), driver.get("value")
            close = (
                existing_value is not None
                and new_value is not None
                and existing.get("currency") == driver.get("currency")
                and abs(float(new_value) - float(existing_value)) <= CONTRADICTION_TOLERANCE * max(abs(float(new_value)), abs(float(existing_value)), 1e-12)
            )
            if close:
                merged_ids = sorted({*(existing.get("evidence_ids") or []), *(driver.get("evidence_ids") or [])})
                existing["evidence_ids"] = merged_ids
                accepted.append(fact)
            else:
                conflicts.append(
                    _refusal(
                        "ai_extraction_conflicts_with_deterministic_driver",
                        (
                            f"extracted value {driver.get('value')} for {driver['kind']} ({driver.get('segment') or 'consolidated'}, {driver.get('period_end')}) "
                            f"conflicts with the deterministic driver value {existing.get('value')} (status {existing.get('status')}); the deterministic row is preserved and no value is selected from extraction"
                        ),
                        stage="extraction",
                        driver_id=existing.get("driver_id"),
                        evidence_ids=driver.get("evidence_ids") or [],
                        kind=driver["kind"],
                    )
                )
            continue
        drivers.append(driver)
        new_drivers.append(driver)
        accepted.append(fact)
    drivers.sort(key=_driver_sort_key)
    pairs, pair_refusals = _build_pairs(drivers, segment_rows, consolidated_revenue)
    coverage = _coverage(segment_rows, pairs, consolidated_revenue)
    counts = _extraction_counts(drivers, pairs)
    refusal_rows: list[dict] = []
    seen_refusals: set[tuple] = set()
    for row in [*(base.get("refusals") or []), *conflicts, *pair_refusals]:
        if not isinstance(row, dict):
            continue
        dedupe_key = (str(row.get("stage") or ""), str(row.get("reason") or ""), str(row.get("detail") or ""), str(row.get("driver_id") or ""), str(row.get("pair_id") or ""), tuple(row.get("evidence_ids") or []))
        if dedupe_key in seen_refusals:
            continue
        seen_refusals.add(dedupe_key)
        refusal_rows.append(row)
    if accepted:
        limitations.append(
            f"validated AI extraction added or corroborated {len(accepted)} operating-driver fact(s) from subject-owned primary evidence (exact quotes); "
            "AI-sourced rows are comparator evidence only and are not adopted as forecast inputs"
        )
    limitations.extend(_definition_change_limitations(drivers))
    provenance = dict(base.get("provenance") or {})
    provenance["ai_extraction"] = {
        "source": "validated_ai_extraction",
        "fact_count": len(facts or []),
        "accepted_fact_count": len(accepted),
        "new_driver_count": len(new_drivers),
        "conflict_count": len(conflicts),
        "evidence_ids": sorted({str(fact.get("evidence_id")) for fact in accepted if isinstance(fact, dict) and fact.get("evidence_id")}),
        "forecast_adoption": False,
        "comparator_only": True,
    }
    return {
        **base,
        "available": counts["drivers"] > 0,
        "driver_count": counts["drivers"],
        "counts": counts,
        "discovered_kinds": sorted({driver["kind"] for driver in drivers if driver.get("status") != "refused"}),
        "drivers": drivers,
        "pairs": pairs,
        "coverage": coverage,
        "refusals": _sorted_refusals(refusal_rows),
        "limitations": dedupe(limitations),
        "provenance": provenance,
    }


# --- public forecasting -------------------------------------------------------------------


def propose_driver_forecast(
    *,
    drivers: dict,
    history: list[dict],
    horizon: int,
    forward_guidance: dict | None = None,
    management_guidance: dict | None = None,
    structured_guidance: dict | None = None,
    base_revenue_override: float | None = None,
    base_year_override: int | None = None,
    subsequent_growth: list[float] | None = None,
) -> dict:
    """Derive revenue-growth and operating-margin paths from drivers/guidance, or refuse.

    ``drivers`` is the output of :func:`extract_operating_drivers`. ``history`` is a list of
    historical rows with ``period_end`` and revenue in ``revenue`` or ``metrics.revenue``
    (an optional ``currency`` on the latest row is honoured for currency checks).

    Guidance may be supplied via ``forward_guidance`` (legacy flat shape, preferred for the
    two-factor path), or the structured-guidance shape may be supplied via any of
    ``forward_guidance`` / ``management_guidance`` / ``structured_guidance``::

        # Legacy two-factor (both factors validated, reconciled pair required)
        {"subscribers": {"status": "validated", "source": "...", "values": [...]},
         "arpu": {"status": "validated", "source": "...", "values": [...], "currency": "USD"},
         "drivers": [{"kind": "units", "year": 2027, "value": 2.2e6, "status": "validated", "source": "..."}]}

        # Legacy growth / margin
        {"revenue_growth": {"status": "validated", "source": "...", "values": [0.12, 0.10]},
         "fx_neutral_growth": {"status": "validated", "source": "...", "values": [0.11, 0.09]},
         "fx": {"status": "validated", "source": "...", "values": [0.01, 0.01]},
         "operating_margin": {"status": "validated", "source": "...", "values": [0.24, 0.25]}}

        # Structured guidance (invest.analysis.guidance.build_structured_guidance shape;
        # rates are fractions, currency levels use unit "bn"/"mn"; range midpoints are
        # used only when both bounds exist)
        {"available": True,
         "by_metric": {"revenue_growth": {"period": "FY2027", "next_period_low": 0.10,
                                          "next_period_high": 0.14, "midpoint": 0.12, "unit": "pct",
                                          "currency": "USD", "evidence_ids": ["E1"]},
                       "operating_margin": {"period": "FY2027", "midpoint": 0.24, "unit": "pct", ...},
                       "revenue": {"period": "FY2027", "midpoint": 51.1, "unit": "bn", "currency": "USD", ...}},
         "commitments": [{"metric": "revenue_growth", "period": "FY2027", "low": 0.10, "high": 0.14,
                          "midpoint": 0.12, "unit": "pct", "currency": "USD", "basis": "yoy",
                          "accounting_basis": "reported", "source_evidence_ids": ["E1"]}],
         "forward_guidance": {"streaming_revenue_growth": {...}, "arr_growth": {...}}}
        # Segment guidance: metric "<segment>_revenue_growth" (revenue-weighted when
        # segment revenues are known); KPI guidance: "<kpi>_growth" + "price_growth".

    Non-GAAP/custom accounting bases, one-sided ranges, quarterly periods, abandoned
    commitments and period/currency-misaligned guidance are refused for that path.

    Resolution order: (1) reconciled two-factor forward path, (2) forward growth /
    structured revenue-level / segment / KPI guidance, (3) damped same-definition
    historical driver trend (>=2 comparable annual periods, validated only; low
    confidence). An operating-margin path (guidance, else damped operating_margin trend)
    is attached independently; a margin-only result has ``revenue_growth=[]``.

    Returns (existing keys preserved, new metadata appended)::

        {
          "available": bool,
          "revenue_growth": [fraction per year],          # [] only when margin-only/refused
          "basis": [{year, volume, price, source, ...}] or [{year, growth, source, ...}],
          "basis_kind": "two_factor"|"growth"|"structured_guidance"|"segment_guidance"|"driver_trend"|None,
          "refusals": [...], "limitations": [...],
          "pair_id"/"pair_ids", "segment"/"segments", "base_revenue", "base_year",
          "currency", "evidence_ids",
          "operating_margin": [fraction per year], "ebit_margin": [same list],
          "margin_basis": [{year, margin, source}], "margin_basis_kind": str|None,
          "margin_source_kind": str|None, "margin_confidence": str|None,
          "source_kind": str|None, "revenue_source_kind": str|None,
          "confidence": "high"|"medium"|"low"|None,
          "provenance": {"revenue": {...}|None, "margin": {...}|None},
        }

    When no path qualifies the function refuses: it never fabricates forward values,
    undamped extrapolations, or zero paths.
    """
    horizon = int(horizon)
    if horizon < 1:
        raise ValueError("horizon must be at least 1")
    drivers = drivers if isinstance(drivers, dict) else {}
    limitations = [str(item) for item in drivers.get("limitations") or [] if item]
    combined_guidance = _combined_forward_guidance(forward_guidance, management_guidance, structured_guidance)
    two_factor, refusals, two_factor_limitations = _two_factor_forecast(drivers, history, horizon, combined_guidance, limitations)
    if two_factor is not None:
        return _attach_margin_path(two_factor, drivers, history, horizon, combined_guidance, two_factor_limitations)
    growth, growth_refusal = _growth_forecast(
        drivers,
        history,
        horizon,
        combined_guidance,
        two_factor_limitations,
        base_revenue_override=base_revenue_override,
        base_year_override=base_year_override,
        subsequent_growth=subsequent_growth,
    )
    if growth is not None:
        return _attach_margin_path(growth, drivers, history, horizon, combined_guidance, two_factor_limitations)
    all_refusals = list(refusals)
    if growth_refusal is not None:
        all_refusals.append(growth_refusal)
    blocking = growth_refusal is not None and str(growth_refusal.get("reason") or "") in _BLOCKING_GUIDANCE_REFUSALS
    trend_limitations = two_factor_limitations
    if not blocking:
        trend, trend_refusal, trend_limitations = _trend_forecast(drivers, history, horizon, two_factor_limitations)
        if trend is not None:
            return _attach_margin_path(trend, drivers, history, horizon, combined_guidance, trend_limitations)
        if trend_refusal is not None:
            all_refusals.append(trend_refusal)
    margin_only = _margin_only_forecast(drivers, history, horizon, combined_guidance, trend_limitations)
    if margin_only is not None:
        return margin_only
    return _unavailable_forecast(all_refusals, trend_limitations)


def _two_factor_forecast(drivers: dict, history: list[dict], horizon: int, forward_guidance, limitations: list[str]) -> tuple[dict | None, list[dict], list[str]]:
    limitations = list(limitations)
    selected, selection_refusal = _select_pairs(drivers)
    if selection_refusal is not None:
        return None, [selection_refusal], limitations

    latest = _latest_history_revenue(history)
    if latest is None:
        pair_years = [int(pair["period_end"][:4]) for pair in selected if str(pair.get("period_end") or "")[:4].isdigit()]
        if not pair_years:
            return None, [_refusal("history_revenue_unavailable", "no usable historical revenue and no driver period is available to anchor year 1", stage="forecast")], limitations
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
            return None, [volume_refusal], limitations
        price_path, price_refusal = _resolve_forward_path(forward_guidance, pair["price_kind"], pair, horizon, start_year, segment_count, pair.get("price_value"))
        if price_refusal is not None:
            return None, [price_refusal], limitations
        resolved.append({"pair": pair, "volume": volume_path, "price": price_path})

    currencies = {row["price"]["currency"] for row in resolved if row["price"].get("currency")}
    if len(currencies) > 1:
        return None, [_refusal("mixed_currency_segments", f"segment revenue paths are expressed in multiple currencies: {sorted(currencies)}", stage="forecast")], limitations
    currency = next(iter(currencies), None)

    base_revenue = sum(float(row["pair"]["reported_revenue_absolute"]) for row in resolved)
    if base_revenue <= 0:
        return None, [_refusal("nonpositive_base_revenue", "reconciled driver revenue is not positive", stage="forecast")], limitations
    if latest is not None:
        history_scale, _history_difference = _match_absolute_scale(latest[1], base_revenue)
        if history_scale is None:
            return (
                None,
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
    return (
        {
            "available": True,
            "revenue_growth": revenue_growth,
            "basis": basis,
            "basis_kind": "two_factor",
            "refusals": [],
            "limitations": dedupe(limitations),
            "pair_id": None if multi else resolved[0]["pair"]["pair_id"],
            "pair_ids": [row["pair"]["pair_id"] for row in resolved],
            "segment": None if multi else resolved[0]["pair"].get("segment"),
            "segments": [row["pair"].get("segment") for row in resolved] if multi else None,
            "base_revenue": round(base_revenue, 6),
            "base_year": base_year,
            "currency": currency,
            "evidence_ids": evidence_ids,
        },
        [],
        limitations,
    )


# --- public application -------------------------------------------------------------------


def apply_driver_forecast(*, assumptions: list[dict], driver_forecast: dict) -> tuple[list[dict], dict]:
    """Replace ``revenue_growth`` (and ``ebit_margin`` when present) values once, surgically.

    The input list is deep-copied. Only the single ``revenue_growth`` row is changed for a
    revenue path, and only the single ``ebit_margin`` row for a margin path; no row is
    appended, and prior values/provenance are preserved in both ``meta`` and each row's
    ``driver_forecast`` block. A second application to the same row is refused (apply-once
    per metric, so no double counting). An unavailable forecast leaves rows untouched; a
    horizon-mismatched or missing row refuses only that metric and is recorded in ``meta``.

    ``meta`` records ``applied``, ``replaced``, ``refused``, ``already_applied``,
    ``prior_values``, ``prior_provenance``, ``new_values``, ``pair_id``, ``basis_kind`` and
    ``evidence_ids`` for the revenue path, plus margin mirrors (``margin_applied``,
    ``margin_replaced``, ``margin_refused``, ``margin_already_applied``,
    ``margin_prior_values``, ``margin_prior_provenance``, ``margin_new_values``,
    ``margin_basis_kind``), ``applied_metrics``, ``source_kind`` and ``confidence``.
    ``basis_kind`` is ``two_factor`` | ``growth`` | ``structured_guidance`` |
    ``segment_guidance`` | ``driver_trend``.
    """
    rows = copy.deepcopy(list(assumptions or []))
    forecast = driver_forecast if isinstance(driver_forecast, dict) else {}
    basis_kind = forecast.get("basis_kind")
    margin_basis_kind = forecast.get("margin_basis_kind") or forecast.get("margin_source_kind")
    margin_raw = forecast.get("operating_margin") or forecast.get("ebit_margin") or []
    margin_present = isinstance(margin_raw, list) and bool(margin_raw)
    meta = {
        "available": bool(forecast.get("available")),
        "applied": False,
        "replaced": False,
        "refused": False,
        "already_applied": False,
        "metric": "revenue_growth",
        "basis_kind": basis_kind,
        "reasons": [],
        "prior_values": None,
        "prior_provenance": None,
        "new_values": None,
        "pair_id": forecast.get("pair_id"),
        "pair_ids": list(forecast.get("pair_ids") or []),
        "evidence_ids": list(forecast.get("evidence_ids") or []),
        "margin_applied": False,
        "margin_replaced": False,
        "margin_refused": False,
        "margin_already_applied": False,
        "margin_basis_kind": margin_basis_kind,
        "margin_prior_values": None,
        "margin_prior_provenance": None,
        "margin_new_values": None,
        "applied_metrics": [],
        "source_kind": forecast.get("source_kind") or basis_kind,
        "confidence": forecast.get("confidence"),
        "margin_confidence": forecast.get("margin_confidence"),
    }
    if not forecast.get("available"):
        meta["refused"] = True
        meta["margin_refused"] = bool(margin_present)
        reasons = [str(item.get("reason")) for item in forecast.get("refusals") or [] if isinstance(item, dict) and item.get("reason")]
        meta["reasons"] = reasons or ["driver_forecast_unavailable"]
        return rows, meta

    growth = forecast.get("revenue_growth")
    growth_present = isinstance(growth, list) and bool(growth)
    if growth_present and any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) for value in growth):
        meta["refused"] = True
        meta["margin_refused"] = bool(margin_present)
        meta["reasons"] = ["driver_forecast_revenue_growth_invalid"]
        return rows, meta
    if not growth_present and not margin_present:
        meta["refused"] = True
        meta["reasons"] = ["driver_forecast_revenue_growth_invalid"]
        return rows, meta

    reasons: list[str] = []
    applied_metrics: list[str] = []

    if growth_present:
        matches = [row for row in rows if isinstance(row, dict) and row.get("metric") == "revenue_growth"]
        if not matches:
            reasons.append("revenue_growth_assumption_row_missing")
        elif len(matches) > 1:
            reasons.append("multiple_revenue_growth_assumption_rows")
        else:
            row = matches[0]
            if row.get("driver_forecast"):
                meta["already_applied"] = True
                reasons.append("driver_forecast_already_applied")
            else:
                raw_prior = row.get("values")
                prior_values = copy.deepcopy(list(raw_prior)) if isinstance(raw_prior, (list, tuple)) else None
                if prior_values is None or len(prior_values) != len(growth):
                    reasons.append(f"horizon_mismatch:{len(prior_values) if prior_values is not None else 'missing'}_vs_{len(growth)}")
                else:
                    prior_provenance = row.get("provenance")
                    prior_evidence_ids = copy.deepcopy(row.get("evidence_ids"))
                    new_values = [round(float(value), 10) for value in growth]
                    pair_ids = list(forecast.get("pair_ids") or ([forecast.get("pair_id")] if forecast.get("pair_id") else []))
                    source = "; ".join(str(item.get("source")) for item in forecast.get("basis") or [] if item.get("source"))
                    row["values"] = new_values
                    row["provenance"] = "derived_calculation"
                    row["evidence_ids"] = list(forecast.get("evidence_ids") or [])
                    if pair_ids:
                        row["rationale"] = (
                            f"Revenue growth derived from reconciled two-factor operating drivers ({', '.join(pair_ids)}); sourced forward volume and price paths, not historical extrapolation."
                        )
                        row["mechanism"] = "two-factor operating driver path: revenue_t = volume_t x price_t reconciled to reported segment revenue"
                        row["uncertainty"] = {"basis": "two-factor operating driver forecast", "pair_ids": pair_ids, "sources": source or None}
                    elif basis_kind == "driver_trend":
                        row["rationale"] = "Revenue growth derived from a damped trend of validated same-definition operating drivers (>=2 comparable periods); low confidence, not forward guidance."
                        row["mechanism"] = "driver-trend operating driver path: damped historical driver trend mapped to revenue_growth"
                        row["uncertainty"] = {"basis": "driver-trend operating driver forecast", "pair_ids": [], "sources": source or None, "confidence": forecast.get("confidence")}
                    elif basis_kind in {"structured_guidance", "segment_guidance"}:
                        row["rationale"] = (
                            "Revenue growth sourced from comparable structured management guidance (revenue growth, revenue level, segment or KPI growth); historical driver trends are not extrapolated."
                        )
                        row["mechanism"] = "structured-guidance operating driver path: revenue_growth_t taken from validated structured guidance"
                        row["uncertainty"] = {"basis": "structured-guidance operating driver forecast", "pair_ids": [], "sources": source or None, "confidence": forecast.get("confidence")}
                    else:
                        row["rationale"] = (
                            "Revenue growth sourced from validated forward growth guidance (reported revenue growth or FX-neutral growth plus a validated FX effect); historical driver trends are not extrapolated."
                        )
                        row["mechanism"] = "growth-based operating driver path: revenue_growth_t taken from validated forward growth guidance"
                        row["uncertainty"] = {"basis": "growth-based operating driver forecast", "pair_ids": [], "sources": source or None}
                    row["driver_forecast"] = {
                        "applied": True,
                        "metric": "revenue_growth",
                        "basis_kind": basis_kind,
                        "pair_ids": pair_ids,
                        "prior_values": prior_values,
                        "prior_provenance": prior_provenance,
                        "prior_evidence_ids": prior_evidence_ids,
                        "sources": source or None,
                        "source_kind": forecast.get("revenue_source_kind") or basis_kind,
                        "confidence": forecast.get("confidence"),
                    }
                    meta.update({"prior_values": prior_values, "prior_provenance": prior_provenance, "new_values": new_values})
                    applied_metrics.append("revenue_growth")

    if margin_present:
        margin_invalid = any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) for value in margin_raw)
        if margin_invalid:
            reasons.append("driver_forecast_margin_invalid")
        else:
            matches = [row for row in rows if isinstance(row, dict) and row.get("metric") == "ebit_margin"]
            if not matches:
                reasons.append("ebit_margin_assumption_row_missing")
            elif len(matches) > 1:
                reasons.append("multiple_ebit_margin_assumption_rows")
            else:
                margin_row = matches[0]
                if margin_row.get("driver_forecast"):
                    meta["margin_already_applied"] = True
                    reasons.append("ebit_margin_driver_forecast_already_applied")
                else:
                    raw_prior = margin_row.get("values")
                    prior_values = copy.deepcopy(list(raw_prior)) if isinstance(raw_prior, (list, tuple)) else None
                    if prior_values is None or len(prior_values) != len(margin_raw):
                        reasons.append(f"ebit_margin_horizon_mismatch:{len(prior_values) if prior_values is not None else 'missing'}_vs_{len(margin_raw)}")
                    else:
                        prior_provenance = margin_row.get("provenance")
                        prior_evidence_ids = copy.deepcopy(margin_row.get("evidence_ids"))
                        new_values = [round(float(value), 10) for value in margin_raw]
                        source = "; ".join(str(item.get("source")) for item in forecast.get("margin_basis") or [] if item.get("source"))
                        provenance = forecast.get("provenance") if isinstance(forecast.get("provenance"), dict) else {}
                        margin_provenance = provenance.get("margin") if isinstance(provenance.get("margin"), dict) else {}
                        margin_row["values"] = new_values
                        margin_row["provenance"] = "derived_calculation"
                        margin_row["evidence_ids"] = list(margin_provenance.get("evidence_ids") or forecast.get("evidence_ids") or [])
                        if margin_basis_kind == "driver_trend":
                            margin_row["rationale"] = (
                                "Operating (EBIT) margin derived from a damped trend of validated same-definition operating_margin drivers (>=2 comparable periods); low confidence, not forward guidance."
                            )
                            margin_row["mechanism"] = "driver-trend operating driver path: damped operating_margin trend mapped to ebit_margin"
                        elif margin_basis_kind in {"structured_guidance", "guidance"}:
                            margin_row["rationale"] = "Operating (EBIT) margin sourced from comparable forward operating-margin guidance mapped to the ebit_margin assumption."
                            margin_row["mechanism"] = "guidance operating driver path: ebit_margin_t taken from validated operating-margin guidance"
                        else:
                            margin_row["rationale"] = "Operating (EBIT) margin sourced from validated forward operating-margin guidance."
                            margin_row["mechanism"] = "guidance operating driver path: ebit_margin_t taken from validated operating-margin guidance"
                        margin_row["uncertainty"] = {"basis": "operating-margin driver forecast", "sources": source or None, "confidence": forecast.get("margin_confidence")}
                        margin_row["driver_forecast"] = {
                            "applied": True,
                            "metric": "ebit_margin",
                            "basis_kind": margin_basis_kind,
                            "pair_ids": [],
                            "prior_values": prior_values,
                            "prior_provenance": prior_provenance,
                            "prior_evidence_ids": prior_evidence_ids,
                            "sources": source or None,
                            "source_kind": margin_basis_kind,
                            "confidence": forecast.get("margin_confidence"),
                        }
                        meta.update({"margin_prior_values": prior_values, "margin_prior_provenance": prior_provenance, "margin_new_values": new_values})
                        applied_metrics.append("ebit_margin")

    meta["applied_metrics"] = applied_metrics
    meta["applied"] = bool(applied_metrics)
    meta["replaced"] = bool(applied_metrics)
    meta["margin_applied"] = "ebit_margin" in applied_metrics
    meta["margin_replaced"] = "ebit_margin" in applied_metrics
    meta["margin_refused"] = bool(margin_present and "ebit_margin" not in applied_metrics)
    if meta["margin_already_applied"] and not meta["already_applied"]:
        meta["already_applied"] = True
    meta["reasons"] = reasons
    meta["refused"] = bool(reasons)
    return rows, meta


# --- WP3 business-driver assessment ---------------------------------------------------------

_ASSESSMENT_KNOWN_KINDS = frozenset(
    {
        "ai_revenue",
        "ai_revenue_share",
        "arm",
        "arpu",
        "arr",
        "contract_duration",
        "customer_acquisition_cost",
        "customers",
        "deferred_revenue",
        "gross_retention",
        "members",
        "net_retention",
        "paid_seats",
        "price",
        "price_growth",
        "renewal_rate",
        "rpo",
        "sales_efficiency",
        "subscribers",
    }
)
_ASSESSMENT_HISTORY_ALIASES = {
    "paid_subscriptions": "subscribers",
    "paid_subscription": "subscribers",
    "subscriptions": "subscribers",
    "subscription_count": "subscribers",
    "average_revenue_per_customer": "arpu",
    "average_revenue_per_user": "arpu",
    "avg_revenue_per_customer": "arpu",
    "average_revenue_per_member": "arm",
    "cac": "customer_acquisition_cost",
    "gross_revenue_retention": "gross_retention",
    "dollar_based_gross_retention": "gross_retention",
    "grr": "gross_retention",
    "net_revenue_retention": "net_retention",
    "dollar_based_net_retention": "net_retention",
    "nrr": "net_retention",
    "artificial_intelligence_revenue": "ai_revenue",
    "ai_related_revenue": "ai_revenue",
    "paid_seat": "paid_seats",
    "contract_term": "contract_duration",
    "average_contract_duration": "contract_duration",
}
_ASSESSMENT_LOWER_IS_BETTER_KINDS = frozenset({"customer_acquisition_cost"})
_AI_TOPIC_PATTERN = re.compile(r"\bai\b|artificial\s+intelligence|ai[_\s-]*(?:revenue|servicing|monetization|monetisation|infrastructure|compute)", _I)


def build_business_driver_assessment(
    operating_drivers,
    *,
    operating_history=None,
    guidance=None,
    competitive_intelligence=None,
    evidence=None,
    evidence_text=None,
) -> dict:
    """Build the WP3 business-driver assessment from validated operating-driver evidence.

    ``operating_drivers`` is normally the output of :func:`extract_operating_drivers`
    (a dict with ``drivers``), a plain list of driver dicts, or ``None``. Only
    ``validated``/``partial`` observations with a numeric value are evidence; qualitative
    and refused captures are counted in the row narrative but never treated as evidence.
    ``operating_history`` may additionally supply observations as driver-shaped dicts, as
    ``{"series": [...]}`` operating-history series (``canonical_metric`` + ``observations``),
    or as period rows with a ``metrics`` mapping; unrecognized shapes contribute nothing.

    The assessment always emits the six generic plan drivers in a fixed order —
    ``customer_growth``, ``pricing``, ``retention``, ``ai_monetization``,
    ``ai_servicing_cost`` and ``growth_efficiency``. A driver with no disclosed
    observations is an ``unknown``/``explicit_unknown`` row with an explicit reason; a
    missing metric is never imputed as zero and never omitted. Retention has direct kinds
    (net/gross retention, renewal rate, contract duration) and proxy kinds (ARR, RPO,
    deferred revenue): proxy-only evidence is ``proxy_limited`` and is explicitly not proof
    of retention. AI servicing cost uses any supplied cloud/infrastructure servicing-cost
    kind (a kind mentioning cloud/infrastructure/servicing/compute/hosting together with a
    cost/expense/spend term); when AI is referenced in evidence, guidance or competitive
    intelligence but no such cost series is disclosed, the servicing-cost row is an explicit
    unknown. ``guidance`` and ``competitive_intelligence`` are consulted only for that AI
    topic context — forward guidance or competitive commentary never substitutes for a
    disclosed historical series. ``evidence``/``evidence_text`` (records, strings, or a
    single string) likewise supply topic context only.

    ``current_direction`` compares the latest observation with the prior observation of the
    same kind in the same comparable group (segment, basis, period type, currency basis,
    accounting basis, currency and unit); GAAP/non-GAAP bases, period types and segments are
    never mixed, and fewer than two comparable periods yields ``unknown``. ``forecast_relevance``
    is mirrored by ``linked_assumption`` (``revenue_growth`` or ``ebit_margin``).

    Returns ``{"available", "rows", "limitations", "counts"}``; ``available`` is true when at
    least one row is evidence-based or proxy-limited.
    """
    raw_drivers = _assessment_raw_drivers(operating_drivers)
    excluded_by_kind: dict[str, int] = {}
    usable: list[dict] = []
    for driver in raw_drivers:
        kind = _assessment_kind(driver.get("kind"))
        if kind is None:
            continue
        status = str(driver.get("status") or "validated").strip().lower()
        value = _num(driver.get("value"))
        if status not in {"validated", "partial"} or value is None:
            excluded_by_kind[kind] = excluded_by_kind.get(kind, 0) + 1
            continue
        observation = _assessment_make_observation(kind, driver, {}, source="drivers")
        if observation is not None:
            usable.append(observation)
    history_observations = _assessment_history_observations(operating_history)
    usable.extend(history_observations)
    usable, conflict_limitations = _assessment_dedupe_observations(usable)

    topic_text = "\n".join(
        _assessment_collect_text(item)
        for item in (evidence, evidence_text, guidance, competitive_intelligence)
        if item is not None
    )
    ai_topic = bool(_AI_TOPIC_PATTERN.search(topic_text)) or any(obs["kind"] in {"ai_revenue", "ai_revenue_share"} for obs in usable)
    servicing_kinds = sorted({obs["kind"] for obs in usable if _assessment_is_servicing_kind(obs["kind"])})

    specs = (
        ("customer_growth", ("customers", "subscribers", "members", "paid_seats"), (), "revenue_volume", "revenue_growth"),
        ("pricing", ("price", "arpu", "arm", "price_growth"), (), "revenue_per_customer", "revenue_growth"),
        ("retention", ("net_retention", "gross_retention", "renewal_rate", "contract_duration"), ("arr", "rpo", "deferred_revenue"), "recurring_revenue_durability", "revenue_growth"),
        ("ai_monetization", ("ai_revenue", "ai_revenue_share"), (), "incremental_revenue", "revenue_growth"),
        ("ai_servicing_cost", tuple(servicing_kinds), (), "gross_margin", "ebit_margin"),
        ("growth_efficiency", ("customer_acquisition_cost", "sales_efficiency"), (), "growth_efficiency", "revenue_growth"),
    )
    unknown_reasons = {
        "customer_growth": "No disclosed customer/subscriber/member/paid-seat observations were supplied; customer growth is undisclosed (not zero) and its direction is unknown.",
        "pricing": "No disclosed price/ARPU/ARM/price-growth observations were supplied; pricing is undisclosed (not zero) and its direction is unknown.",
        "retention": "No direct retention observations (net/gross retention, renewal rate or contract duration) and no ARR/RPO/deferred-revenue proxy observations were supplied; retention is undisclosed (not zero) and its direction is unknown.",
        "ai_monetization": (
            "AI is referenced in the supplied evidence, guidance or competitive intelligence but no AI revenue or AI revenue-share observations were supplied; AI monetization is undisclosed (not zero)."
            if ai_topic
            else "No AI revenue or AI revenue-share observations were supplied; AI monetization is undisclosed (not zero) and its direction is unknown."
        ),
        "ai_servicing_cost": (
            "AI is referenced in the supplied evidence, guidance or competitive intelligence but no quantified cloud/infrastructure servicing-cost observations were supplied; AI servicing cost is undisclosed (not zero)."
            if ai_topic
            else "No cloud/infrastructure servicing-cost observations were supplied; AI servicing cost is undisclosed (not zero) and its direction is unknown."
        ),
        "growth_efficiency": "No customer-acquisition-cost or sales-efficiency observations were supplied; growth efficiency is undisclosed (not zero) and its direction is unknown.",
    }
    unknown_mitigations = {
        "customer_growth": ["Seek disclosed paid customer/subscriber/member/seat counts; until disclosed, treat customer growth as unknown rather than assuming zero growth."],
        "pricing": ["Seek disclosed price/ARPU/ARM evidence; until disclosed, treat revenue per customer as unknown rather than assuming flat pricing."],
        "retention": ["Seek direct net/gross retention, renewal-rate or contract-duration disclosure; until disclosed, treat recurring-revenue durability as unknown."],
        "ai_monetization": ["Seek disclosed AI revenue or AI revenue-share figures; until disclosed, treat incremental AI revenue as unknown rather than assuming zero."],
        "ai_servicing_cost": ["Seek quantified AI/cloud servicing or infrastructure cost disclosure; until disclosed, treat gross-margin sensitivity to AI servicing cost as unknown rather than assuming zero or margin-neutral servicing."],
        "growth_efficiency": ["Seek disclosed customer-acquisition-cost or sales-efficiency evidence; until disclosed, treat growth efficiency as unknown rather than assuming zero acquisition cost."],
    }

    rows: list[dict] = []
    limitations: list[str] = list(conflict_limitations)
    for driver_name, direct_kinds, proxy_kinds, forecast_relevance, linked_assumption in specs:
        direct_obs = [obs for obs in usable if obs["kind"] in direct_kinds]
        proxy_obs = [obs for obs in usable if obs["kind"] in proxy_kinds]
        historical = _assessment_historical_text(
            driver_name,
            direct_kinds,
            proxy_kinds,
            direct_obs,
            proxy_obs,
            excluded_by_kind,
            unknown_reasons[driver_name],
        )
        kind_directions: list[str] = []
        for kind in direct_kinds:
            kind_directions.extend(_assessment_kind_directions([obs for obs in direct_obs if obs["kind"] == kind]))
        direction, direction_note = _assessment_aggregate_direction(kind_directions)
        if direct_obs:
            status = "evidence_based"
            confidence = "evidence_based"
            mitigations: list[str] = []
        elif proxy_obs:
            status = "proxy_limited"
            confidence = "explicit_unknown"
            direction = "unknown"
            mitigations = [
                "ARR/RPO/deferred revenue are not proof of retention; seek direct net/gross retention, renewal-rate or contract-duration disclosure before treating recurring-revenue durability as evidence-based.",
                "Do not infer a retention direction from ARR/RPO or deferred-revenue levels.",
            ]
        else:
            status = "unknown"
            confidence = "explicit_unknown"
            direction = "unknown"
            mitigations = list(unknown_mitigations[driver_name])
        if status != "evidence_based":
            limitations.append(f"{driver_name}: {unknown_reasons[driver_name]}" if status == "unknown" else "retention: only proxy evidence (ARR/RPO/deferred revenue) is available; ARR/RPO are not proof of retention and retention direction is unknown")
        elif direction == "unknown" and direction_note == "insufficient":
            limitations.append(f"{driver_name}: current direction is unknown because fewer than two comparable observations share the same kind, segment, basis, period type, currency basis and accounting basis; GAAP/non-GAAP bases and period types are never mixed")
        elif direction == "unknown" and direction_note == "conflicting":
            limitations.append(f"{driver_name}: comparable series give conflicting directions {sorted(set(kind_directions))}; the aggregated direction is unknown rather than mixing kinds, segments or bases")
        excluded_count = sum(excluded_by_kind.get(kind, 0) for kind in (*direct_kinds, *proxy_kinds))
        if excluded_count:
            limitations.append(f"{driver_name}: {excluded_count} qualitative/refused observation(s) were excluded from evidence-based assessment")
        rows.append(
            {
                "driver": driver_name,
                "historical_evidence": historical,
                "current_direction": direction,
                "forecast_relevance": forecast_relevance,
                "confidence": confidence,
                "status": status,
                "evidence_ids": sorted({eid for obs in (*direct_obs, *proxy_obs) for eid in obs["evidence_ids"]}),
                "mitigations": mitigations,
                "linked_assumption": linked_assumption,
            }
        )
    if guidance is not None or competitive_intelligence is not None:
        limitations.append("guidance and competitive intelligence were consulted only for AI topic context; they do not substitute for disclosed historical operating-driver observations")
    if operating_history is not None and operating_history and not history_observations:
        limitations.append("operating_history was supplied but contained no recognized driver observations for the assessed kinds; no values were inferred from financial history alone")
    counts = {
        "rows": len(rows),
        "evidence_based": sum(1 for row in rows if row["status"] == "evidence_based"),
        "proxy_limited": sum(1 for row in rows if row["status"] == "proxy_limited"),
        "unknown": sum(1 for row in rows if row["status"] == "unknown"),
        "improving": sum(1 for row in rows if row["current_direction"] == "improving"),
        "deteriorating": sum(1 for row in rows if row["current_direction"] == "deteriorating"),
        "stable": sum(1 for row in rows if row["current_direction"] == "stable"),
        "unknown_direction": sum(1 for row in rows if row["current_direction"] == "unknown"),
    }
    return {
        "available": counts["evidence_based"] > 0 or counts["proxy_limited"] > 0,
        "rows": rows,
        "limitations": dedupe(limitations),
        "counts": counts,
    }


def _assessment_raw_drivers(value) -> list[dict]:
    if isinstance(value, dict):
        drivers = value.get("drivers")
        if isinstance(drivers, list):
            return [driver for driver in drivers if isinstance(driver, dict)]
        collected = [
            {"kind": key, **item}
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
            if isinstance(item, dict) and ("value" in item or "kind" in item)
        ]
        return collected
    if isinstance(value, (list, tuple)):
        return [driver for driver in value if isinstance(driver, dict)]
    return []


def _assessment_kind(raw) -> str | None:
    if raw is None:
        return None
    cleaned = re.sub(r"[\s\-]+", "_", str(raw).strip().lower()).strip("_")
    if not cleaned:
        return None
    if cleaned in _ASSESSMENT_HISTORY_ALIASES:
        return _ASSESSMENT_HISTORY_ALIASES[cleaned]
    if cleaned in _ASSESSMENT_KNOWN_KINDS or _assessment_is_servicing_kind(cleaned):
        return cleaned
    return None


def _assessment_is_servicing_kind(kind: str) -> bool:
    lowered = str(kind).lower()
    has_topic = any(token in lowered for token in ("cloud", "infrastructure", "servicing", "compute", "hosting"))
    has_cost = any(token in lowered for token in ("cost", "expense", "spend", "spending"))
    return has_topic and has_cost


def _assessment_period_type(raw) -> str | None:
    if raw is None:
        return None
    cleaned = re.sub(r"[\s\-]+", "_", str(raw).strip().lower()).strip("_")
    aliases = {"quarter": "quarterly", "qtr": "quarterly", "full_year": "annual", "fy": "annual", "year": "annual"}
    return aliases.get(cleaned, cleaned or None)


def _assessment_accounting_basis(raw) -> str | None:
    if raw is None:
        return None
    cleaned = re.sub(r"[\s\-]+", "_", str(raw).strip().lower()).strip("_")
    if cleaned in {"non_gaap", "nongaap", "adjusted", "adj"}:
        return "adjusted"
    if cleaned in {"gaap", "us_gaap"}:
        return "gaap"
    return cleaned or None


def _assessment_currency_basis(raw) -> str | None:
    if raw is None:
        return None
    cleaned = re.sub(r"[\s\-]+", "_", str(raw).strip().lower()).strip("_")
    if cleaned in {"constant_currency", "fx_neutral", "fxneutral", "constant_fx"}:
        return "constant_currency"
    return cleaned or None


def _assessment_make_observation(kind: str, mapping: dict, fallback: dict, *, source: str, status_default: str = "validated") -> dict | None:
    raw_value = mapping.get("value") if mapping.get("value") is not None else fallback.get("value")
    value = _num(raw_value)
    if value is None:
        return None
    period_end = str(mapping.get("period_end") or fallback.get("period_end") or "").strip()[:10]
    evidence_ids: list[str] = []
    for holder in (mapping, fallback):
        raw_ids = holder.get("evidence_ids")
        if isinstance(raw_ids, (list, tuple, set)):
            evidence_ids.extend(str(item) for item in raw_ids if item)
        single = holder.get("evidence_id")
        if single:
            evidence_ids.append(str(single))
    segment = mapping.get("segment") or fallback.get("segment")
    basis_raw = mapping.get("basis") or fallback.get("basis") or fallback.get("definition") or mapping.get("definition")
    unit_raw = mapping.get("unit") or fallback.get("unit") or _DRIVER_UNITS.get(kind)
    return {
        "kind": kind,
        "segment": str(segment).strip() if segment else None,
        "basis": str(basis_raw).strip().lower() if basis_raw else "period",
        "period_type": _assessment_period_type(mapping.get("period_type") or mapping.get("period_kind") or fallback.get("period_type") or fallback.get("period_kind")),
        "period_end": period_end,
        "value": float(value),
        "unit": str(unit_raw).strip().lower() if unit_raw else None,
        "currency": _normalise_currency(mapping.get("currency") or fallback.get("currency")),
        "currency_basis": _assessment_currency_basis(mapping.get("currency_basis") or fallback.get("currency_basis")),
        "accounting_basis": _assessment_accounting_basis(mapping.get("accounting_basis") or fallback.get("accounting_basis")),
        "status": str(mapping.get("status") or fallback.get("status") or status_default).strip().lower(),
        "evidence_ids": sorted(set(evidence_ids)),
        "source": source,
    }


def _assessment_history_observations(history) -> list[dict]:
    observations: list[dict] = []
    if isinstance(history, dict):
        series = history.get("series")
        if isinstance(series, list):
            for entry in series:
                if not isinstance(entry, dict):
                    continue
                kind = _assessment_kind(entry.get("canonical_metric") or entry.get("metric") or entry.get("kind"))
                if kind is None:
                    continue
                entry_observations = entry.get("observations")
                if isinstance(entry_observations, list):
                    for item in entry_observations:
                        if isinstance(item, dict):
                            obs = _assessment_make_observation(kind, item, entry, source="history")
                            if obs is not None:
                                observations.append(obs)
                    continue
                values = entry.get("values")
                periods = entry.get("periods")
                if isinstance(values, list) and isinstance(periods, list):
                    for period, value in zip(periods, values, strict=False):
                        obs = _assessment_make_observation(kind, {"period_end": period, "value": value}, entry, source="history")
                        if obs is not None:
                            observations.append(obs)
            return observations
        for key in ("drivers", "observations"):
            nested = history.get(key)
            if isinstance(nested, list):
                observations.extend(_assessment_history_observations(nested))
        if observations:
            return observations
        observations.extend(_assessment_history_row_observations(history))
        return observations
    if isinstance(history, (list, tuple)):
        for item in history:
            if not isinstance(item, dict):
                continue
            if isinstance(item.get("series"), list) or (item.get("kind") is None and "value" not in item and ("canonical_metric" in item or "observations" in item)):
                observations.extend(_assessment_history_observations(item if isinstance(item.get("series"), list) else {"series": [item]}))
                continue
            kind = _assessment_kind(item.get("kind"))
            if kind is not None and item.get("value") is not None:
                obs = _assessment_make_observation(kind, item, {}, source="history")
                if obs is not None:
                    observations.append(obs)
                continue
            observations.extend(_assessment_history_row_observations(item))
    return observations


def _assessment_history_row_observations(row: dict) -> list[dict]:
    observations: list[dict] = []
    metrics = row.get("metrics") if isinstance(row.get("metrics"), dict) else None
    items = list(metrics.items()) if metrics is not None else list(row.items())
    meta_keys = {"period_end", "period_start", "period", "currency", "segment", "basis", "definition", "accounting_basis", "currency_basis", "evidence_id", "evidence_ids", "status", "unit", "period_type", "period_kind", "published_at", "available_at", "as_of", "metrics"}
    for key, value in items:
        if str(key).lower() in meta_keys:
            continue
        kind = _assessment_kind(key)
        if kind is None:
            continue
        if isinstance(value, dict) and "value" in value:
            merged = {**row, **value}
            obs = _assessment_make_observation(kind, merged, {}, source="history")
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            obs = _assessment_make_observation(kind, {"value": value}, row, source="history")
        else:
            continue
        if obs is not None:
            observations.append(obs)
    return observations


def _assessment_collect_text(value) -> str:
    parts: list[str] = []
    if isinstance(value, str):
        parts.append(value)
    elif isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str):
                parts.append(key)
            parts.append(_assessment_collect_text(item))
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            parts.append(_assessment_collect_text(item))
    return " ".join(part for part in parts if part)


def _assessment_comparable_key(observation: dict) -> tuple:
    return (
        observation["kind"],
        (observation.get("segment") or "").strip().lower(),
        (observation.get("basis") or "period").strip().lower(),
        observation.get("period_type") or "",
        observation.get("currency_basis") or "",
        observation.get("accounting_basis") or "",
        observation.get("currency") or "",
        observation.get("unit") or _DRIVER_UNITS.get(observation["kind"], ""),
    )


def _assessment_is_fraction_observation(observation: dict) -> bool:
    return observation.get("unit") in {"fraction", "ratio"} or observation["kind"] in _RATE_KINDS or observation["kind"] in _RATIO_KINDS


def _assessment_values_close(left: float, right: float, observation: dict) -> bool:
    if _assessment_is_fraction_observation(observation):
        return abs(left - right) <= 0.005
    denominator = max(abs(left), abs(right), 1e-12)
    return abs(left - right) / denominator <= CONTRADICTION_TOLERANCE


def _assessment_dedupe_observations(usable: list[dict]) -> tuple[list[dict], list[str]]:
    grouped: dict[tuple, list[dict]] = {}
    periodless: list[dict] = []
    for observation in usable:
        if observation.get("period_end"):
            grouped.setdefault((*_assessment_comparable_key(observation), observation["period_end"]), []).append(observation)
        else:
            periodless.append(observation)
    merged: list[dict] = []
    limitations: list[str] = []
    for key in sorted(grouped, key=lambda item: tuple(str(part) for part in item)):
        group = grouped[key]
        representative = min(group, key=lambda obs: (tuple(obs["evidence_ids"]), obs["source"]))
        values = sorted({obs["value"] for obs in group})
        conflicted = any(not _assessment_values_close(values[0], other, representative) for other in values[1:])
        if conflicted:
            limitations.append(
                f"conflicting values for {representative['kind']} at {key[-1]} were excluded from the business-driver assessment; no value is selected (values: {', '.join(_format_value(value) for value in values)})"
            )
            continue
        combined = dict(representative)
        combined["evidence_ids"] = sorted({eid for obs in group for eid in obs["evidence_ids"]})
        combined["status"] = "partial" if any(obs["status"] == "partial" for obs in group) else representative["status"]
        merged.append(combined)
    merged.extend(periodless)
    merged.sort(key=lambda obs: (obs["kind"], obs.get("period_end") or "", tuple(obs["evidence_ids"])))
    return merged, limitations


def _assessment_valid_period(observation: dict) -> bool:
    period = str(observation.get("period_end") or "")
    if len(period) < 10:
        return False
    try:
        date.fromisoformat(period[:10])
    except ValueError:
        return False
    return True


def _assessment_kind_directions(observations: list[dict]) -> list[str]:
    grouped: dict[tuple, list[dict]] = {}
    for observation in observations:
        if _assessment_valid_period(observation):
            grouped.setdefault(_assessment_comparable_key(observation), []).append(observation)
    directions: list[str] = []
    for key in sorted(grouped, key=lambda item: tuple(str(part) for part in item)):
        by_period: dict[str, dict] = {}
        for observation in grouped[key]:
            by_period[observation["period_end"]] = observation
        ordered = [by_period[period] for period in sorted(by_period)]
        if len(ordered) < 2:
            continue
        latest, prior = ordered[-1], ordered[-2]
        delta = float(latest["value"]) - float(prior["value"])
        if _assessment_is_fraction_observation(latest):
            material = abs(delta) >= 0.005
        elif float(prior["value"]) != 0.0:
            material = abs(delta) / abs(float(prior["value"])) >= 0.01
        else:
            material = delta != 0.0
        if not material:
            directions.append("stable")
            continue
        lower_is_better = latest["kind"] in _ASSESSMENT_LOWER_IS_BETTER_KINDS or _assessment_is_servicing_kind(latest["kind"])
        improving = delta < 0 if lower_is_better else delta > 0
        directions.append("improving" if improving else "deteriorating")
    return directions


def _assessment_aggregate_direction(kind_directions: list[str]) -> tuple[str, str]:
    if not kind_directions:
        return "unknown", "insufficient"
    distinct = set(kind_directions)
    if "improving" in distinct and "deteriorating" in distinct:
        return "unknown", "conflicting"
    if "improving" in distinct:
        return "improving", "comparable"
    if "deteriorating" in distinct:
        return "deteriorating", "comparable"
    return "stable", "comparable"


def _assessment_historical_text(
    driver_name: str,
    direct_kinds: tuple[str, ...],
    proxy_kinds: tuple[str, ...],
    direct_obs: list[dict],
    proxy_obs: list[dict],
    excluded_by_kind: dict[str, int],
    unknown_reason: str,
) -> str:
    parts: list[str] = []
    for kind in (*direct_kinds, *proxy_kinds):
        observations = sorted(
            [obs for obs in (*direct_obs, *proxy_obs) if obs["kind"] == kind],
            key=lambda obs: (obs.get("period_end") or "", tuple(obs["evidence_ids"])),
        )
        if observations:
            periods = sorted(obs["period_end"] for obs in observations if obs.get("period_end"))
            latest = observations[-1]
            latest_period = latest.get("period_end") or "period not stated"
            latest_value = _format_value(latest["value"])
            unit = latest.get("unit") or _DRIVER_UNITS.get(kind) or ""
            suffix = f" {unit}" if unit else ""
            if periods:
                parts.append(f"{kind}: {len(observations)} observation(s) {periods[0]}..{periods[-1]}, latest {latest_period} = {latest_value}{suffix}")
            else:
                parts.append(f"{kind}: {len(observations)} observation(s) (period_end not stated), latest = {latest_value}{suffix}")
        elif excluded_by_kind.get(kind, 0):
            parts.append(f"{kind}: {excluded_by_kind[kind]} qualitative/refused observation(s) excluded (no validated/partial evidence)")
    if not parts:
        return unknown_reason
    text = "; ".join(parts)
    if proxy_obs and not direct_obs:
        text += "; ARR/RPO/deferred-revenue observations are proxies only and are not proof of retention"
    if direct_obs or proxy_obs:
        return text
    return f"{text}; {unknown_reason}"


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


def _parse_month_date(text: str) -> date | None:
    cleaned = re.sub(r"\s+", " ", text.strip()).replace("Sept", "Sep")
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%B %d %Y", "%b %d %Y"):
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    return None


def _period_from_match(match: re.Match) -> date | None:
    groups = match.groupdict()
    if groups.get("quarter") and groups.get("quarter_year"):
        quarter = int(groups["quarter"])
        month = quarter * 3
        day = {3: 31, 6: 30, 9: 30, 12: 31}[month]
        return date(int(groups["quarter_year"]), month, day)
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
    year = _YEAR_ONLY_PATTERN.search(text)
    if year:
        return date(int(year.group("year")), 12, 31)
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
    if best is not None:
        return best[1]
    year_match: tuple[tuple[int, int], date] | None = None
    for match in _YEAR_ONLY_PATTERN.finditer(text):
        distance = abs((match.start() + match.end()) // 2 - anchor)
        key = (distance, -match.start())
        if year_match is None or key < year_match[0]:
            year_match = (key, date(int(match.group("year")), 12, 31))
    return year_match[1] if year_match else None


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
    record_scale = _scale_from_record(record, metadata)
    record_period, record_period_start = _record_period(record, metadata)
    segment, consolidated_explicit = _segment_scope_for_record(text, record, metadata, segment_names)
    # Collect facts first so a specific kind (streaming revenue, installed base,
    # maintenance capex, ...) can suppress the generic capture of the same figure.
    collected: list[tuple[str, _RawFact]] = []
    for kind, patterns, context_terms in _PATTERN_GROUPS:
        for fact in _collect_facts(text, patterns, kind, record_scale):
            if context_terms is not None and not _has_context(text, fact.start, fact.end, context_terms):
                continue
            collected.append((kind, fact))
    suppressed_kinds: set[int] = set()
    for _index, (kind, fact) in enumerate(collected):
        targets = _SUPPRESSES_KINDS.get(kind)
        if not targets:
            continue
        for other_index, (other_kind, other_fact) in enumerate(collected):
            if other_kind in targets and fact.start < other_fact.end and other_fact.start < fact.end:
                suppressed_kinds.add(other_index)
    candidates: list[_Candidate] = []
    for index, (_kind, fact) in enumerate(collected):
        if index in suppressed_kinds:
            continue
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
                consolidated_explicit=consolidated_explicit,
            )
        )
    return candidates


def _has_context(text: str, start: int, end: int, terms: tuple[str, ...]) -> bool:
    window = text[max(0, start - 120) : min(len(text), end + 120)].lower()
    return any(term in window for term in terms)


def _collect_facts(text: str, patterns: tuple[re.Pattern, ...], kind: str, record_scale: tuple[float, str | None] | None = None) -> list[_RawFact]:
    facts: list[_RawFact] = []
    for pattern in patterns:
        for match in pattern.finditer(text):
            groups = match.groupdict()
            raw_value = match.group("value").replace(",", "")
            parsed = float(raw_value)
            scale: float | None = None
            scale_source: str | None = None
            scale_text: str | None = None
            if kind in _BPS_KINDS:
                value = parsed / 10000.0
                currency = None
            elif kind in _RATE_KINDS:
                value = parsed / 100.0
                currency = None
            elif kind in _RATIO_KINDS:
                matched = match.group(0).lower()
                value = parsed / 100.0 if ("%" in matched or "percent" in matched) else parsed
                currency = None
            else:
                scale_word = str(groups.get("scale") or "").strip().lower()
                if scale_word:
                    scale = _SCALE_FACTORS[scale_word]
                    scale_source = "explicit_word"
                    scale_text = scale_word
                else:
                    oil_scale = _oil_abbreviation_scale(match.group(0)) if kind in {"volume", "reserves"} else None
                    if oil_scale is not None:
                        scale, scale_text = oil_scale
                        scale_source = "explicit_word"
                    else:
                        context = _scale_from_context(text, match.start(), match.end()) or record_scale
                        if context is not None:
                            scale, scale_text = context
                            scale_source = "explicit_word"
                        elif kind in _MONETARY_KINDS:
                            scale = 1.0
                            scale_source = "assumed"
                value = parsed * scale if scale is not None else parsed
                currency = _normalise_currency(groups.get("currency"))
            if str(groups.get("direction") or "").strip().lower() in _NEGATIVE_DIRECTIONS:
                value = -abs(value)
            fact = _RawFact(
                kind=kind,
                value=value,
                currency=currency,
                start=match.start(),
                end=match.end(),
                unit=_unit_for_fact(kind, text, match.start(), match.end()),
                scale=scale,
                scale_source=scale_source,
                scale_text=scale_text,
            )
            _merge_fact(facts, fact)
    return facts


def _oil_abbreviation_scale(matched: str) -> tuple[float, str] | None:
    """Scale for abbreviated oil/gas volumes: mm* = millions, m* = thousands (industry convention)."""
    lowered = matched.lower()
    if re.search(r"\bmm(?:boe|bbl|mcfe|mcf|cf)\b", lowered):
        return 1e6, "mm"
    if re.search(r"\bm(?:boe|bbl|mcfe|mcf)\b", lowered):
        return 1e3, "m"
    return None


def _scale_from_context(text: str, start: int, end: int) -> tuple[float, str] | None:
    """Return an explicit scale stated in the value's unit/column context."""
    window = text[max(0, start - 48) : min(len(text), end + 64)]
    for pattern in _SCALE_CONTEXT_PATTERNS:
        match = pattern.search(window)
        if match is None:
            continue
        token = match.group("context_scale").lower().rstrip("s")
        factor = _SCALE_FACTORS.get(token)
        if factor is not None:
            return factor, token
    return None


def _scale_from_record(record: dict, metadata: dict) -> tuple[float, str | None] | None:
    """Return a scale declared by the evidence record's unit/column metadata."""
    for key in ("value_scale", "scale", "value_unit", "revenue_unit", "currency_unit", "unit"):
        raw = record.get(key) if record.get(key) is not None else metadata.get(key)
        if raw is None:
            continue
        if isinstance(raw, (int, float)) and not isinstance(raw, bool):
            if float(raw) in _MONETARY_SCALES:
                return float(raw), None
            continue
        match = _RECORD_SCALE_TOKEN.search(str(raw))
        if match is None:
            continue
        token = match.group(1).lower().rstrip("s")
        factor = _SCALE_FACTORS.get(token)
        if factor is not None:
            return factor, token
    return None


def _category_for_kind(kind: str) -> str:
    return "financial_observation" if kind in _FINANCIAL_OBSERVATION_KINDS else "operating_kpi"


def _normalize_value(kind: str, value: float | None, unit: str) -> tuple[float | None, str | None]:
    if value is None:
        return None, None
    if kind in _MONETARY_KINDS:
        return round(float(value) / 1_000_000.0, 9), _NORMALIZATION_SCALE_UNIT
    return float(value), unit


def _detect_period_type(text: str, start: int, end: int, kind: str) -> str | None:
    if kind in _STOCK_COUNT_KINDS:
        return None
    window_start = max(0, start - 110)
    window = text[window_start : min(len(text), end + 110)].lower()
    window = re.sub(r"year[-\s]over[-\s]year|yoy|versus\s+(?:last|prior)\s+year", " ", window)
    anchor = start - window_start

    def nearest(pattern: str) -> int | None:
        best: int | None = None
        for match in re.finditer(pattern, window):
            distance = abs((match.start() + match.end()) // 2 - anchor)
            if best is None or distance < best:
                best = distance
        return best

    quarter = nearest(r"\bq[1-4]\b|\bquarter|\bthree\s+months\b|\b3\s+months\b")
    annual = nearest(r"\b(?:full[-\s]?year|fiscal\s+year|calendar\s+year|annual|year\s+ended|year|fy\s?\d{4})\b|\btwelve\s+months\b|\b12\s+months\b")
    year_to_date = nearest(r"\b(?:six|nine)\s+months\b|\bytd\b")
    monthly = nearest(r"\bmonth\b|\bone\s+month\b|\bmonthly\b")
    candidates = [(distance, label) for distance, label in ((quarter, "quarterly"), (annual, "annual"), (year_to_date, "year_to_date"), (monthly, "monthly")) if distance is not None]
    if not candidates:
        return None
    return min(candidates)[1]


def _detect_currency_basis(text: str, start: int, end: int, kind: str) -> str | None:
    window = text[max(0, start - 80) : min(len(text), end + 80)].lower()
    if re.search(r"constant[-\s]?currency|fx[-\s]?neutral|f/x[-\s]?neutral|foreign[-\s]?exchange[-\s]?neutral", window):
        return "constant_currency"
    return "reported" if kind in _MONETARY_KINDS else None


def _detect_accounting_basis(text: str, start: int, end: int) -> str | None:
    """Explicit GAAP vs adjusted (non-GAAP) definition marker near the fact; None if unstated."""
    window = text[max(0, start - 80) : min(len(text), end + 80)].lower()
    if re.search(r"\bnon[-\s]?gaap\b|\badjusted\b", window):
        return "adjusted"
    if re.search(r"\bgaap\b", window):
        return "gaap"
    if re.search(r"\breported\s+basis\b", window):
        return "reported"
    return None


def _unit_for_fact(kind: str, text: str, start: int, end: int) -> str | None:
    if kind in {"passenger_yield", "rasm", "casm", "lifting_cost", "refining_margin"}:
        window = text[max(0, start - 30) : min(len(text), end + 30)].lower()
        if kind == "lifting_cost" and re.search(r"\bper\s+(?:boe|bbl)\b|/\s*(?:boe|bbl)\b", window):
            return "currency/boe"
        return _DRIVER_UNITS[kind]
    if kind == "tangible_book_value_per_share":
        return _DRIVER_UNITS[kind]
    if kind == "capacity":
        window = text[max(0, start - 30) : min(len(text), end + 30)].lower()
        if "wafer" in window:
            return "wafers/month" if "month" in window else "wafers"
        return _DRIVER_UNITS[kind]
    if kind not in {"volume", "reserves", "price"}:
        return None
    window = text[max(0, start - 30) : min(len(text), end + 30)].lower()
    if kind in {"volume", "reserves"}:
        per_day = bool(re.search(r"\bper\s+day\b|/\s*(?:d|day)\b|\ba\s+day\b", window))
        if re.search(r"\bmm?cf(?:e)?\b|\bmcfe\b", window):
            return "mcfe/day" if per_day else "mcfe"
        boe = "boe" in window
        if per_day:
            return "boe/day" if boe else "barrels/day"
        return "boe" if boe else "barrels"
    if re.search(r"\bper\s+boe\b|/\s*boe\b", window):
        return "currency/boe"
    if re.search(r"\bper\s+(?:barrel|bbl)\b|/\s*bbl\b", window):
        return "currency/barrel"
    return None


def _merge_fact(facts: list[_RawFact], fact: _RawFact) -> None:
    for index, existing in enumerate(facts):
        if existing.kind != fact.kind or existing.unit != fact.unit:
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
    consolidated_explicit: bool = False,
) -> _Candidate:
    period = record_period or _nearest_period(text, fact.start)
    period_explicit = period is not None
    period = period or cutoff
    basis = _detect_basis(text, fact.start, fact.end, fact.kind)
    currency = _normalise_currency(fact.currency or record_currency) if fact.kind in _MONETARY_KINDS else None
    unit = fact.unit or _DRIVER_UNITS[fact.kind]
    period_type = _detect_period_type(text, fact.start, fact.end, fact.kind)
    currency_basis = _detect_currency_basis(text, fact.start, fact.end, fact.kind)
    accounting_basis = _detect_accounting_basis(text, fact.start, fact.end)
    limitations: list[str] = []
    status = "validated"
    reason: str | None = None

    if accounting_basis == "adjusted":
        limitations.append(
            f"definition/basis: {fact.kind} is reported on an adjusted (non-GAAP) basis; it is retained separately from GAAP/reported values and must not be merged or trended across definitions"
        )
        if fact.kind not in _INHERENTLY_ADJUSTED_KINDS:
            status = _downgrade(status, "partial")
    elif accounting_basis == "gaap":
        limitations.append(f"definition/basis: {fact.kind} is reported on a GAAP basis; compare only with GAAP/reported-basis values of the same definition")

    if period_explicit and period > cutoff:
        limitations.append(f"period_end {period.isoformat()} is after as_of {cutoff.isoformat()}; forward-dated values are not historical operating drivers")
        status = "qualitative"
    if not period_explicit:
        limitations.append(f"driver period is not explicitly stated; period_end defaults to as_of {cutoff.isoformat()} and the value is not fully validated")
        status = _downgrade(status, _incomplete_status(fact.kind))
    if fact.kind in _STOCK_COUNT_KINDS and basis == "unstated":
        limitations.append("count basis (average vs ending) is not stated; the count cannot be validated for a two-factor path")
        status = _downgrade(status, _incomplete_status(fact.kind))
    if segment is None and len(segment_names) > 1 and consolidated_explicit:
        # Explicitly company-total observations are validated at consolidated scope; they
        # are not downgraded merely because the issuer reports multiple segments. Segment
        # attribution is simply not claimed.
        limitations.append("driver scope is explicitly consolidated/company-total; no segment attribution is claimed")
    elif segment is None and len(segment_names) > 1:
        limitations.append("driver scope is consolidated/unknown for a multi-segment issuer; segment reconciliation is not possible")
        status = _downgrade(status, _incomplete_status(fact.kind))

    bound, low, high = _detect_bound(text, fact.start, fact.end, fact.value)
    if bound is not None:
        limitations.append(f"{fact.kind} is reported as a one-sided bound ({bound}); the exact value is unknown and the bound cannot be reconciled quantitatively")
        status = _downgrade(status, "partial")

    if fact.kind in _LEVEL_MONETARY_KINDS and fact.scale_source == "assumed":
        limitations.append(_NORMALIZATION_LIMITATION)
        status = _downgrade(status, "partial")

    if fact.kind in _MONETARY_KINDS and currency is None:
        status = "refused"
        reason = "currency_required"
        limitations.append(f"{fact.kind} requires an explicit currency; a missing currency is not inferred")
    elif fact.kind in _RATIO_KINDS and not -2.0 <= fact.value <= 10.0:
        status = "refused"
        reason = "fraction_out_of_range"
        limitations.append(f"{fact.kind} must be a ratio in [-2, 10] (percentage form is converted); parsed value {fact.value:.6g} is out of range")
    elif fact.kind in _RATE_KINDS and not -1.0 <= fact.value <= 1.0:
        status = "refused"
        reason = "fraction_out_of_range"
        limitations.append(f"{fact.kind} must be a fraction in [-1, 1] (percentage form is converted); parsed value {fact.value:.6g} is out of range")
    elif fact.kind in _BPS_KINDS and not -0.5 <= fact.value <= 0.5:
        status = "refused"
        reason = "fraction_out_of_range"
        limitations.append(f"{fact.kind} basis-point change converts to a fraction that must be in [-0.5, 0.5]; parsed value {fact.value:.6g} is out of range")
    elif fact.kind in _NONNEGATIVE_RATE_KINDS and fact.value < 0:
        status = "refused"
        reason = "nonnegative_value_required"
        limitations.append(f"{fact.kind} must be nonnegative")
    elif fact.kind not in _RATE_KINDS and fact.kind not in _BPS_KINDS and fact.kind not in _RATIO_KINDS and (fact.value < 0 or not math.isfinite(fact.value)):
        status = "refused"
        reason = "nonnegative_value_required"
        limitations.append(f"{fact.kind} must be finite and nonnegative")

    stored_value = None if status == "refused" else fact.value
    normalized_value, normalized_unit = _normalize_value(fact.kind, stored_value, unit)
    return _Candidate(
        kind=fact.kind,
        value=stored_value,
        currency=currency,
        segment=segment,
        period_start=record_period_start,
        period_end=period.isoformat(),
        basis=basis,
        evidence_ids={evidence_id},
        status=status,
        limitations=limitations,
        reason=reason,
        unit=unit,
        low=None if status == "refused" else low,
        high=None if status == "refused" else high,
        bound=bound,
        category=_category_for_kind(fact.kind),
        value_scale=fact.scale if fact.kind in _MONETARY_KINDS else None,
        value_scale_source=fact.scale_source if fact.kind in _MONETARY_KINDS else None,
        value_scale_text=fact.scale_text if fact.kind in _MONETARY_KINDS else None,
        normalized_value=normalized_value,
        normalized_unit=normalized_unit,
        period_type=period_type,
        currency_basis=currency_basis,
        accounting_basis=accounting_basis,
    )


def _detect_bound(text: str, start: int, end: int, value: float) -> tuple[str | None, float | None, float | None]:
    before = text[max(0, start - 24) : start].lower()
    after = text[end : end + 24].lower()
    if re.search(r"(?:at\s+least|more\s+than|greater\s+than|no\s+less\s+than|in\s+excess\s+of)\s*$", before):
        return "at_least", value, None
    if re.search(r"(?:at\s+most|up\s+to|no\s+more\s+than|less\s+than|below)\s*$", before):
        return "at_most", None, value
    if re.match(r"\s*(?:or\s+more|or\s+greater|and\s+above)\b", after):
        return "at_least", value, None
    if re.match(r"\s*(?:or\s+less|or\s+fewer|and\s+below)\b", after):
        return "at_most", None, value
    return None, None, None


def _incomplete_status(kind: str) -> str:
    return "qualitative" if kind in _LEGACY_KINDS else "partial"


def _downgrade(current: str, target: str) -> str:
    return target if _STATUS_RANK.get(target, 3) > _STATUS_RANK.get(current, 0) else current


def _derive_fx_candidates(candidates: list[_Candidate]) -> list[_Candidate]:
    reported: dict[tuple, list[_Candidate]] = {}
    neutral: dict[tuple, list[_Candidate]] = {}
    for candidate in candidates:
        if candidate.value is None:
            continue
        key = (candidate.segment, candidate.period_end)
        if candidate.kind == "revenue_growth":
            reported.setdefault(key, []).append(candidate)
        elif candidate.kind == "fx_neutral_growth":
            neutral.setdefault(key, []).append(candidate)
    derived: list[_Candidate] = []
    for key in sorted(reported, key=lambda item: (item[0] or "", item[1])):
        if key not in neutral:
            continue
        reported_group = reported[key]
        neutral_group = neutral[key]
        reported_values = {round(float(candidate.value), 10) for candidate in reported_group}
        neutral_values = {round(float(candidate.value), 10) for candidate in neutral_group}
        if len(reported_values) != 1 or len(neutral_values) != 1:
            continue
        reported_candidate = min(reported_group, key=lambda candidate: tuple(sorted(candidate.evidence_ids)))
        neutral_candidate = min(neutral_group, key=lambda candidate: tuple(sorted(candidate.evidence_ids)))
        if reported_candidate.accounting_basis and neutral_candidate.accounting_basis and reported_candidate.accounting_basis != neutral_candidate.accounting_basis:
            continue
        fx_value = float(reported_candidate.value) - float(neutral_candidate.value)
        status = _downgrade(reported_candidate.status, neutral_candidate.status)
        derived.append(
            _Candidate(
                kind="fx",
                value=fx_value,
                currency=None,
                segment=key[0],
                period_start=reported_candidate.period_start or neutral_candidate.period_start,
                period_end=key[1],
                basis=reported_candidate.basis,
                evidence_ids=set(reported_candidate.evidence_ids) | set(neutral_candidate.evidence_ids),
                status=status,
                limitations=[
                    (
                        f"FX effect is derived as reported revenue growth ({float(reported_candidate.value):.4%}) minus FX-neutral growth ({float(neutral_candidate.value):.4%}); "
                        f"the {'tailwind' if fx_value >= 0 else 'headwind'} contribution is {abs(fx_value):.2%}"
                    )
                ],
                category=_category_for_kind("fx"),
                period_type=reported_candidate.period_type or neutral_candidate.period_type,
                accounting_basis=reported_candidate.accounting_basis or neutral_candidate.accounting_basis,
            )
        )
    return derived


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
    if kind in {"arpu", "arm", "price", "passenger_yield", "rasm", "casm", "lifting_cost", "refining_margin", "fuel_efficiency"}:
        return "average" if "average" in window else "period"
    if kind in {"occupancy", "load_factor", "capacity_utilization"}:
        return "average" if "average" in window else "point_in_time"
    if kind == "take_rate":
        return "annual" if re.search(r"fiscal|full[-\s]?year|annual", window) else "period"
    if kind in {"backlog", "deferred_revenue", "deposits", "loan_balances", "content_commitments", "fleet_commitments", "tangible_book_value_per_share", "reserves"}:
        return "point_in_time"
    if kind in {"revenue_growth", "volume_growth", "price_growth", "fx_neutral_growth", "same_store_sales", "loan_growth", "deposit_growth", "margin_change", "fx"}:
        return "year_over_year" if re.search(r"year[-\s]over[-\s]year|yoy|versus\s+(?:last|prior)\s+year", window) else "period"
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


_CONSOLIDATED_SCOPES = frozenset({"consolidated", "total", "group", "company", "all", "companywide", "company wide", "company-wide", "enterprise"})


def _segment_scope_for_record(text: str, record: dict, metadata: dict, segment_names: list[str]) -> tuple[str | None, bool]:
    """Return (segment, explicitly_consolidated) for one evidence record.

    ``explicitly_consolidated`` is True only when the record's own segment field states
    a company-total scope; an absent/unknown scope returns (None, False) so validation
    can keep its conservative downgrade for unattributed multi-segment observations.
    """
    explicit = record.get("segment") if record.get("segment") is not None else metadata.get("segment")
    if explicit is not None:
        name = str(explicit).strip()
        if _segment_key(name) in {_segment_key(scope) for scope in _CONSOLIDATED_SCOPES} or name.lower() in _CONSOLIDATED_SCOPES:
            return (segment_names[0] if len(segment_names) == 1 else None), len(segment_names) != 1
        for candidate in segment_names:
            if _same_segment(candidate, name):
                return candidate, False
        return name, False
    if not segment_names:
        return None, False
    mentioned = [name for name in segment_names if _mentioned(text, name)]
    if mentioned:
        mentioned.sort(key=lambda name: (-len(name), name.lower()))
        longest = mentioned[0]
        tied = [name for name in mentioned if len(name) == len(longest)]
        return (tied[0] if len(tied) == 1 else None), False
    return (segment_names[0] if len(segment_names) == 1 else None), False


def _segment_for_record(text: str, record: dict, metadata: dict, segment_names: list[str]) -> str | None:
    return _segment_scope_for_record(text, record, metadata, segment_names)[0]


def _mentioned(text: str, name: str) -> bool:
    key = _segment_key(name)
    if not key:
        return False
    # Punctuation-insensitive mention of the normalised segment name (also matches the
    # name without a trailing generic "Segment" suffix, which evidence text often omits).
    token_pattern = r"[^A-Za-z0-9]+".join(re.escape(token) for token in key.split())
    if re.search(rf"(?<![A-Za-z0-9]){token_pattern}(?![A-Za-z0-9])", text, _I):
        return True
    # Unambiguous geography abbreviations for the canonical key.
    abbreviation = {"europe middle east africa": r"EMEA", "asia pacific": r"(?:APAC|A\.?\s*Pacific)", "united states": r"U\.?S\.?A?\.?"}.get(key)
    return bool(abbreviation and re.search(rf"(?<![A-Za-z0-9]){abbreviation}(?![A-Za-z0-9])", text, _I))


def _same_segment(left: str | None, right: str | None) -> bool:
    if left is None or right is None:
        return left is None and right is None
    left_key, right_key = _segment_key(left), _segment_key(right)
    return bool(left_key) and left_key == right_key


# --- finalisation, conflicts and coverage ----------------------------------------------------


def _candidate_key(candidate: _Candidate) -> tuple:
    return (
        candidate.kind,
        candidate.segment,
        candidate.period_end,
        candidate.basis,
        candidate.unit or _DRIVER_UNITS[candidate.kind],
        candidate.period_type or "",
        candidate.currency_basis or "",
        candidate.accounting_basis or "",
    )


def _finalise_candidates(candidates: list[_Candidate]) -> tuple[list[dict], list[dict]]:
    driving = [candidate for candidate in candidates if candidate.value is not None and candidate.status in {"validated", "partial", "qualitative"}]
    refused = [candidate for candidate in candidates if candidate.value is None]
    grouped: dict[tuple, list[_Candidate]] = {}
    for candidate in driving:
        key = _candidate_key(candidate)
        grouped.setdefault(key, []).append(candidate)

    drivers: list[dict] = []
    refusals: list[dict] = []
    for key in sorted(grouped, key=lambda item: (item[0], item[1] or "", item[2], item[3], item[4], item[5], item[6], item[7])):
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
                    unit=key[4],
                    currency=next(iter(currencies)) if len(currencies) == 1 else None,
                    basis=key[3],
                    evidence_ids=tuple(evidence_ids),
                    status="refused",
                    limitations=(limitation,),
                    category=_category_for_kind(key[0]),
                    period_type=key[5] or None,
                    currency_basis=key[6] or None,
                    accounting_basis=key[7] or None,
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
            merged.limitations = dedupe(merged.limitations)
        drivers.append(_candidate_to_driver(merged).as_dict())

    for candidate in refused:
        driver_id = _driver_id(
_candidate_key(candidate),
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
                unit=candidate.unit or _DRIVER_UNITS[candidate.kind],
                currency=candidate.currency,
                basis=candidate.basis,
                evidence_ids=tuple(sorted(candidate.evidence_ids)),
                status="refused",
                limitations=tuple(candidate.limitations),
                category=candidate.category,
                value_scale=candidate.value_scale,
                value_scale_source=candidate.value_scale_source,
                value_scale_text=candidate.value_scale_text,
                normalized_value=None,
                normalized_unit=candidate.normalized_unit,
                period_type=candidate.period_type,
                currency_basis=candidate.currency_basis,
                accounting_basis=candidate.accounting_basis,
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
        unit=ordered[0].unit,
        low=ordered[0].low,
        high=ordered[0].high,
        bound=ordered[0].bound,
        category=ordered[0].category,
        value_scale=ordered[0].value_scale,
        value_scale_source=ordered[0].value_scale_source,
        value_scale_text=ordered[0].value_scale_text,
        normalized_value=ordered[0].normalized_value,
        normalized_unit=ordered[0].normalized_unit,
        period_type=ordered[0].period_type,
        currency_basis=ordered[0].currency_basis,
        accounting_basis=ordered[0].accounting_basis,
    )
    for candidate in ordered:
        merged.evidence_ids.update(candidate.evidence_ids)
        merged.limitations.extend(candidate.limitations)
        merged.status = _downgrade(merged.status, candidate.status)
        if merged.value_scale_source == "assumed" and candidate.value_scale_source == "explicit_word":
            merged.value_scale = candidate.value_scale
            merged.value_scale_source = candidate.value_scale_source
            merged.value_scale_text = candidate.value_scale_text
            merged.normalized_value = candidate.normalized_value
    merged.limitations = dedupe(merged.limitations)
    return merged


def _candidate_to_driver(candidate: _Candidate) -> OperatingDriver:
    return OperatingDriver(
        driver_id=_driver_id(
_candidate_key(candidate),
            candidate.status,
        ),
        kind=candidate.kind,
        segment=candidate.segment,
        period_start=candidate.period_start,
        period_end=candidate.period_end,
        value=candidate.value,
        unit=candidate.unit or _DRIVER_UNITS[candidate.kind],
        currency=candidate.currency,
        basis=candidate.basis,
        evidence_ids=tuple(sorted(candidate.evidence_ids)),
        status=candidate.status,
        limitations=tuple(candidate.limitations),
        low=candidate.low,
        high=candidate.high,
        bound=candidate.bound,
        category=candidate.category,
        value_scale=candidate.value_scale,
        value_scale_source=candidate.value_scale_source,
        value_scale_text=candidate.value_scale_text,
        normalized_value=candidate.normalized_value,
        normalized_unit=candidate.normalized_unit,
        period_type=candidate.period_type,
        currency_basis=candidate.currency_basis,
        accounting_basis=candidate.accounting_basis,
    )


def _driver_sort_key(driver: dict) -> tuple:
    return (
        driver["kind"],
        driver["segment"] or "",
        driver["period_end"],
        driver["basis"],
        driver.get("period_type") or "",
        driver.get("currency_basis") or "",
        driver.get("accounting_basis") or "",
        driver["status"],
        driver["driver_id"],
    )


def _driver_qualifier(period_type: str | None, currency_basis: str | None, accounting_basis: str | None = None) -> str:
    parts: list[str] = []
    if period_type and period_type != "annual":
        parts.append(period_type)
    if currency_basis == "constant_currency":
        parts.append(currency_basis)
    if accounting_basis:
        parts.append(accounting_basis)
    return "_".join(parts)


def _driver_id(key: tuple, suffix: str) -> str:
    kind, segment, period_end, basis = key[:4]
    period_type = key[5] if len(key) > 5 else None
    currency_basis = key[6] if len(key) > 6 else None
    accounting_basis = key[7] if len(key) > 7 else None
    parts = [kind, _slug(segment or "consolidated"), period_end, _slug(basis)]
    qualifier = _driver_qualifier(period_type, currency_basis, accounting_basis)
    if qualifier:
        parts.append(_slug(qualifier))
    parts.append(_slug(suffix))
    return ":".join(parts)


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value).lower()).strip("_") or "na"


def _definition_change_limitations(drivers: list[dict]) -> list[str]:
    """Disclose when a kind/segment series carries incompatible definitions.

    Covers both same-period coexistence (GAAP vs adjusted for one period) and changes
    of definition across periods in a series (which would silently corrupt a trend).
    """
    usable = [driver for driver in drivers if driver["status"] in {"validated", "partial", "qualitative"}]
    messages: list[str] = []
    for basis_field in ("accounting_basis", "currency_basis"):
        grouped: dict[tuple, set[str]] = {}
        periods: dict[tuple, set[str]] = {}
        for driver in usable:
            value = driver.get(basis_field)
            if not value:
                continue
            key = (driver["kind"], driver.get("segment"))
            grouped.setdefault(key, set()).add(str(value))
            periods.setdefault(key, set()).add(str(driver.get("period_end") or ""))
        for (kind, segment), values in sorted(grouped.items(), key=lambda item: (str(item[0][0]), item[0][1] or "")):
            if len(values) > 1:
                period_list = sorted(periods.get((kind, segment)) or [])
                messages.append(
                    f"definition/basis change disclosed for {kind} in {segment or 'consolidated'} (periods {period_list}): "
                    f"multiple {basis_field} values {sorted(values)} are retained separately; they are not comparable and must not be merged, averaged or trended across definitions"
                )
    return messages


def _extraction_counts(drivers: list[dict], pairs: list[dict]) -> dict:
    usable = [driver for driver in drivers if driver["status"] in {"validated", "partial"}]
    operating_drivers = [driver for driver in usable if driver["category"] == "operating_kpi"]
    return {
        "financial_observations": sum(1 for driver in usable if driver["category"] == "financial_observation"),
        "operating_kpis": len(operating_drivers),
        "drivers": len(operating_drivers),
        "economic_drivers": len({driver["kind"] for driver in operating_drivers}),
        "reconciled_identities": sum(1 for pair in pairs if pair.get("reconciled")),
        "quantified_dependencies": 0,
        "drivers_affecting_forecasts": 0,
    }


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
            volume_candidates = sorted((driver for driver in group if driver["kind"] == volume_kind), key=_driver_preference)
            price_candidates = sorted((driver for driver in group if driver["kind"] == price_kind), key=_driver_preference)
            if not volume_candidates or not price_candidates:
                continue
            best: tuple[tuple, dict, dict] | None = None
            for volume in volume_candidates:
                for price in price_candidates:
                    if not _period_types_compatible(volume.get("period_type"), price.get("period_type")):
                        continue
                    exact = bool(volume.get("period_type")) and volume.get("period_type") == price.get("period_type")
                    key = (0 if exact else 1, _driver_preference(volume), _driver_preference(price))
                    if best is None or key < best[0]:
                        best = (key, volume, price)
            if best is None:
                evidence_ids = sorted({eid for driver in [*volume_candidates, *price_candidates] for eid in driver["evidence_ids"]})
                refusals.append(
                    _refusal(
                        "factor_period_type_mismatch",
                        f"{volume_kind} ({sorted({driver.get('period_type') for driver in volume_candidates})}) and {price_kind} ({sorted({driver.get('period_type') for driver in price_candidates})}) report different annual/quarterly period types for {segment or 'consolidated'} at {period_end}",
                        stage="reconciliation",
                        segment=segment,
                        kind=volume_kind,
                        evidence_ids=evidence_ids,
                    )
                )
                continue
            volume = best[1]
            price = best[2]
            pair, refusal = _reconcile_pair(volume, price, segment_rows, consolidated_revenue)
            pairs.append(pair)
            if refusal is not None:
                refusals.append(refusal)
    pairs.sort(key=lambda pair: pair["pair_id"])
    return pairs, refusals


def _period_types_compatible(left: str | None, right: str | None) -> bool:
    return left is None or right is None or str(left).lower() == str(right).lower()


def _driver_preference(driver: dict) -> tuple:
    return (_BASIS_RANK.get(driver["basis"], 9), driver["driver_id"])


def _reconcile_pair(volume: dict, price: dict, segment_rows: list[dict], consolidated_revenue: float | None) -> tuple[dict, dict | None]:
    period_type = volume.get("period_type") if volume.get("period_type") == price.get("period_type") else (volume.get("period_type") or price.get("period_type"))
    period_qualifier = f":{_slug(period_type)}" if period_type and period_type != "annual" else ""
    pair_id = f"pair:{volume['kind']}_x_{price['kind']}:{_slug(volume['segment'] or 'consolidated')}:{volume['period_end']}{period_qualifier}"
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
        "period_type": period_type,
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
    consolidated_pair_ids: list[str] = []
    segment_complete = bool(complete)
    if consolidated_revenue is not None and segment_rows:
        if total_revenue > consolidated_revenue * (1.0 + RECONCILIATION_TOLERANCE):
            overlapping = True
            complete = False
        else:
            remainder = max(0.0, consolidated_revenue - total_revenue)
            if multi and consolidated_revenue > 0 and remainder / consolidated_revenue > RECONCILIATION_TOLERANCE:
                complete = False
        # A reconciled consolidated pair (already reconciled to the consolidated total in
        # _reconcile_pair) covers the company at consolidated scope even when segment
        # pairs are absent; coverage must not read 0% merely because the pair is unscoped
        # by segment. Segment coverage takes precedence when it is complete.
        segment_complete = bool(complete)
        consolidated_pairs = [pair for pair in validated_pairs if pair["segment"] is None]
        consolidated_pair_ids = sorted(pair["pair_id"] for pair in consolidated_pairs)
        if consolidated_pairs and not complete and not overlapping:
            complete = True
            covered_revenue = consolidated_revenue
            fraction = 1.0
    if not segment_rows:
        consolidated_pairs = [pair for pair in validated_pairs if pair["segment"] is None]
        complete = bool(consolidated_pairs)
        covered_revenue = sum(pair["reported_revenue_absolute"] for pair in consolidated_pairs)
        total_revenue = consolidated_revenue
        fraction = 1.0 if consolidated_pairs else None
    scope = "segment" if segment_rows else ("consolidated" if validated_pairs else "unavailable")
    if segment_rows and not segment_complete and consolidated_pair_ids and complete:
        scope = "consolidated"
    return {
        "multi_segment": multi,
        "scope": scope,
        "consolidated_pair_ids": consolidated_pair_ids,
        "segments": per_segment,
        "total_revenue": total_revenue if segment_rows else consolidated_revenue,
        "covered_revenue": covered_revenue,
        "coverage_fraction": fraction,
        "complete": bool(complete),
        "remainder_revenue": remainder,
        "overlapping_revenue": overlapping,
        "basis": "Coverage is measured on reported segment revenue; a segment is covered only by a reconciled two-factor pair. A reconciled consolidated pair covers the company at consolidated scope. Company-level forecasts require every revenue-bearing segment to be covered with no unexplained remainder, or a reconciled consolidated pair.",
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
        # Consolidated-scope coverage: a single reconciled pair at company-total scope
        # (coverage.scope == "consolidated") is a valid company-level path on its own.
        if coverage.get("scope") == "consolidated":
            consolidated = [pair for pair in pairs if pair.get("segment") is None]
            if len(consolidated) == 1:
                return consolidated, None
            if len(consolidated) > 1:
                return [], _refusal(
                    "multiple_reconciled_pairs_ambiguous",
                    "multiple reconciled consolidated pairs exist; a single company-level path cannot be selected without double counting",
                    stage="coverage",
                )
        required = sorted(entry["segment"] for entry in coverage.get("segments") or [] if entry.get("revenue") is not None and entry.get("revenue") > 0)
        required_by_key = {_segment_key(name): name for name in required}
        by_key: dict[str, list[dict]] = {}
        for pair in pairs:
            segment = pair.get("segment")
            if segment is None:
                # An unscoped consolidated alternative is ignored when segment pairs cover
                # every required segment below; it is not double-counted with them.
                continue
            by_key.setdefault(_segment_key(str(segment)), []).append(pair)
        if sorted(by_key) != sorted(required_by_key):
            missing = sorted(required_by_key[key] for key in set(required_by_key) - set(by_key))
            extra = sorted({str(pair.get("segment")) for key in set(by_key) - set(required_by_key) for pair in by_key[key]})
            return [], _refusal("incomplete_segment_coverage", f"reconciled pairs do not cover every revenue-bearing segment; missing={missing} unexpected={extra}", stage="coverage")
        ambiguous = sorted({str(pair.get("segment")) for entries in by_key.values() if len(entries) > 1 for pair in entries})
        if ambiguous:
            return [], _refusal("ambiguous_segment_pair", f"multiple reconciled two-factor pairs exist for segment(s) {ambiguous}", stage="coverage")
        selected = [by_key[_segment_key(name)][0] for name in required]
        if len({pair["period_end"] for pair in selected}) > 1:
            return [], _refusal("segment_pair_period_mismatch", "reconciled segment pairs do not share the same period end", stage="coverage")
        return selected, None
    if len(pairs) > 1:
        return [], _refusal(
            "multiple_reconciled_pairs_ambiguous", "multiple reconciled two-factor pairs exist; a single company-level path cannot be selected without double counting", stage="coverage"
        )
    return [pairs[0]], None


# --- structured guidance normalisation ----------------------------------------------------
#
# Accepts, in addition to the legacy flat shapes, the structured guidance produced by
# ``invest.analysis.guidance.build_structured_guidance`` (and equivalent nested shapes):
#   {"by_metric": {metric: {period, next_period_low, next_period_high, midpoint, unit,
#                            currency, evidence_ids, ...}},
#    "commitments": [{metric, period, low, high, midpoint, unit, currency, basis,
#                     accounting_basis, change_type, bound, source_evidence_ids, ...}],
#    "forward_guidance": {metric: entry} | [entry, ...],
#    "management_guidance": {...nested by_metric/commitments/forward_guidance...}}
# Rate values follow guidance.py conventions (fractions, unit "pct"); percent-point
# values > 1 are converted. Currency levels follow its "bn"/"mn" unit conventions.
# Non-GAAP/custom accounting bases, FX-neutral levels, one-sided ranges, quarterly
# periods and abandoned commitments are normalised to *invalid* entries carrying an
# explicit ``_invalid_reason`` so downstream resolution refuses instead of guessing.

_GUIDANCE_RATE_KINDS_EXTRA = frozenset({"segment_revenue_growth", "segment_revenue"})
_GUIDANCE_KPI_GROWTH_ALIASES = _OPERATING_DRIVER_DATA["guidance_kpi_growth_aliases"]


def _source_list(forward_guidance) -> list[dict]:
    if isinstance(forward_guidance, dict) and isinstance(forward_guidance.get("_sources"), list):
        return [source for source in forward_guidance["_sources"] if isinstance(source, dict)]
    return [forward_guidance] if isinstance(forward_guidance, dict) else []


def _combined_forward_guidance(*sources) -> dict | None:
    dicts = [source for source in sources if isinstance(source, dict)]
    if not dicts:
        return None
    if len(dicts) == 1:
        return dicts[0]
    return {"_sources": dicts}


def _slug_key(value) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", str(value or "").lower())).strip()


_SEGMENT_ALIASES = _OPERATING_DRIVER_DATA["segment_aliases"]


def _segment_key(value) -> str:
    """Canonical segment/geography identity for matching evidence labels to segment financials.

    Normalises case/punctuation, drops a trailing generic "segment(s)" suffix and a
    leading "the", and resolves only unambiguous geography abbreviations (EMEA, APAC,
    A. Pacific, U.S.). Distinct segments are never merged by fuzzy similarity.
    """
    tokens = _slug_key(value).split()
    if tokens and tokens[0] == "the":
        tokens = tokens[1:]
    if tokens and tokens[-1] in {"segment", "segments"}:
        tokens = tokens[:-1]
    key = " ".join(tokens)
    return _SEGMENT_ALIASES.get(key, key)


def _normalise_accounting_basis_value(value) -> str | None:
    if value is None:
        return None
    text = re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower()).strip("_")
    if not text:
        return None
    if text in {"non_gaap", "nongaap", "adjusted", "custom", "non_gaap_adjusted"}:
        return "adjusted"
    if text in {"gaap", "reported", "reported_basis", "us_gaap"}:
        return "gaap" if text != "reported_basis" else "reported"
    return text


def _guidance_metric_kind(metric, basis=None, change_type=None) -> tuple[str | None, str | None, str]:
    guidance_metric = re.sub(r"[^a-z0-9]+", "_", str(metric or "").strip().lower()).strip("_")
    basis_l = str(basis or "").strip().lower()
    change_l = str(change_type or "").strip().lower()
    fx_basis = basis_l in {"fx_neutral", "constant_currency", "fx-neutral", "constant-currency"} or "fx" in change_l or "constant_currency" in change_l
    if not guidance_metric:
        return None, None, guidance_metric
    if guidance_metric in {"revenue_growth", "sales_growth", "top_line_growth", "top_line"}:
        return ("fx_neutral_growth" if fx_basis else "revenue_growth"), None, guidance_metric
    if guidance_metric == "fx_neutral_growth":
        return "fx_neutral_growth", None, guidance_metric
    if guidance_metric == "fx":
        return "fx", None, guidance_metric
    if guidance_metric in {"revenue", "revenue_level", "sales", "net_revenue", "total_revenue", "net_sales"}:
        return "revenue", None, guidance_metric
    if guidance_metric in {"operating_margin", "ebit_margin", "operating_income_margin"}:
        return "operating_margin", None, guidance_metric
    if guidance_metric == "gross_margin":
        return "gross_margin", None, guidance_metric
    if guidance_metric.endswith("_revenue_growth") and len(guidance_metric) > len("_revenue_growth"):
        return "segment_revenue_growth", guidance_metric[: -len("_revenue_growth")], guidance_metric
    if guidance_metric.endswith("_revenue") and len(guidance_metric) > len("_revenue"):
        return "segment_revenue", guidance_metric[: -len("_revenue")], guidance_metric
    if guidance_metric.endswith("_growth") and len(guidance_metric) > len("_growth"):
        prefix = guidance_metric[: -len("_growth")]
        return _GUIDANCE_KPI_GROWTH_ALIASES.get(prefix, f"{prefix}_growth"), None, guidance_metric
    if guidance_metric in _DRIVER_UNITS:
        return guidance_metric, None, guidance_metric
    return None, None, guidance_metric


def _period_year_and_quarter(period_raw) -> tuple[int | None, bool]:
    if period_raw is None:
        return None, False
    text = str(period_raw)
    quarterly = bool(re.search(r"\bq[1-4](?:\d{4})?\b|quarter|three\s+months|six\s+months", text, _I))
    match = re.search(r"\bFY\s?(\d{4})\b|\b(20\d{2})\b", text, _I)
    year = None
    if match:
        raw = match.group(1) or match.group(2)
        year = int(raw)
    return year, quarterly


def _normalize_guidance_rate(value, unit) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    unit_l = str(unit or "").strip().lower()
    if unit_l in {"bps", "basis_points", "basis_point"} and abs(number) > 1.0:
        return number / 10000.0
    if abs(number) > 1.0:
        if unit_l in {"fraction", "decimal"}:
            return None
        return number / 100.0
    return number


def _normalize_guidance_money(value, unit, entry: dict | None = None) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    token = str(unit or "").strip().lower()
    scale_raw = (entry or {}).get("value_scale")
    if isinstance(scale_raw, (int, float)) and not isinstance(scale_raw, bool) and float(scale_raw) in _MONETARY_SCALES:
        factor = float(scale_raw)
        return number * factor if factor != 1.0 or abs(number) < 1e12 else number
    if isinstance(scale_raw, str) and scale_raw.strip():
        token = scale_raw.strip().lower()
    factors = {
        "bn": 1e9,
        "billion": 1e9,
        "billions": 1e9,
        "b": 1e9,
        "mn": 1e6,
        "million": 1e6,
        "millions": 1e6,
        "m": 1e6,
        "thousand": 1e3,
        "thousands": 1e3,
        "k": 1e3,
    }
    factor = factors.get(token, 1.0)
    if factor in {1e9, 1e6} and abs(number) >= 1e9:
        factor = 1.0
    return number * factor


def _guidance_value_normalizer(kind: str, unit, entry: dict):
    def normalise(value):
        if kind in _RATE_KINDS or kind in _RATIO_KINDS or kind in _GUIDANCE_RATE_KINDS_EXTRA or kind.endswith("_growth") or kind == "fx":
            return _normalize_guidance_rate(value, unit)
        if kind in _LEVEL_MONETARY_KINDS or kind == "revenue":
            return _normalize_guidance_money(value, unit, entry)
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return number if math.isfinite(number) and not isinstance(value, bool) else None

    return normalise


def _structured_candidate(item: dict, metric_hint, origin: str) -> dict | None:
    metric = item.get("metric") or item.get("kind") or metric_hint
    metric_segment_hint = None
    if isinstance(metric, str) and "#" in metric:
        # Segment-scoped by_metric keys use "metric#Segment"; keep the base metric parseable and
        # carry the segment into the candidate so it is not silently dropped.
        metric, metric_segment_hint = metric.split("#", 1)
        metric_segment_hint = metric_segment_hint.strip() or None
    kind, segment_from_metric, guidance_metric = _guidance_metric_kind(metric, item.get("basis"), item.get("change_type"))
    if kind is None:
        return None
    segment = item.get("segment") or item.get("segment_name") or segment_from_metric or metric_segment_hint
    period_raw = item.get("period") or item.get("period_end") or item.get("fiscal_period")
    period_year, quarterly = _period_year_and_quarter(period_raw)
    unit = item.get("unit")
    accounting_basis = _normalise_accounting_basis_value(item.get("accounting_basis"))
    basis_raw = str(item.get("basis") or "").strip().lower()
    bound = item.get("bound")
    low = item.get("low") if item.get("low") is not None else item.get("next_period_low")
    high = item.get("high") if item.get("high") is not None else item.get("next_period_high")
    invalid_reason: str | None = None
    status_raw = str(item.get("status") or "").strip().lower()
    if bool(item.get("abandoned")) or status_raw == "abandoned":
        invalid_reason = "guidance_abandoned"
    elif accounting_basis is not None and accounting_basis not in {"reported", "gaap"}:
        invalid_reason = "guidance_basis_incomparable"
    elif quarterly:
        invalid_reason = "guidance_period_quarterly"
    elif status_raw and status_raw not in {"validated", "pending", "met", "missed", "forward", "active"}:
        invalid_reason = "forward_path_not_validated"
    elif bound in {"min", "max"} or (bool(item.get("directional") or bound) and ((low is None) != (high is None))):
        invalid_reason = "guidance_range_one_sided"
    normalise = _guidance_value_normalizer(kind, unit, item)
    payload_kind: str | None = None
    payload = None
    if isinstance(item.get("year_values"), dict) and item["year_values"]:
        converted: dict[int, float] = {}
        ok = True
        for year_key, raw in item["year_values"].items():
            try:
                year_int = int(year_key)
            except (TypeError, ValueError):
                ok = False
                break
            converted_value = normalise(raw)
            if converted_value is None:
                ok = False
                break
            converted[year_int] = converted_value
        if ok and converted:
            payload_kind, payload = "year_values", converted
        else:
            invalid_reason = invalid_reason or "guidance_values_invalid"
    elif isinstance(item.get("values"), list) and item["values"]:
        converted_list = [normalise(raw) for raw in item["values"]]
        if all(converted is not None for converted in converted_list):
            payload_kind, payload = "values", converted_list
        else:
            invalid_reason = invalid_reason or "guidance_values_invalid"
    elif isinstance(item.get("growth_rates"), list) and item["growth_rates"]:
        converted_rates = []
        ok = True
        for raw in item["growth_rates"]:
            rate_value = normalise(raw)
            if rate_value is None:
                ok = False
                break
            converted_rates.append(rate_value)
        if ok:
            payload_kind, payload = "growth_rates", converted_rates
        else:
            invalid_reason = invalid_reason or "guidance_values_invalid"
    elif item.get("value") is not None:
        scalar = normalise(item["value"])
        if scalar is None:
            invalid_reason = invalid_reason or "guidance_values_invalid"
        else:
            payload_kind, payload = "value", scalar
    elif item.get("midpoint") is not None:
        scalar = normalise(item["midpoint"])
        if scalar is None:
            invalid_reason = invalid_reason or "guidance_values_invalid"
        else:
            payload_kind, payload = "value", scalar
    elif low is not None and high is not None:
        scalar = normalise((float(low) + float(high)) / 2.0)
        if scalar is None:
            invalid_reason = invalid_reason or "guidance_values_invalid"
        else:
            payload_kind, payload = "value", scalar
    elif low is not None or high is not None:
        invalid_reason = invalid_reason or "guidance_range_one_sided"
    if payload_kind is None and invalid_reason is None:
        invalid_reason = "guidance_values_missing"
    evidence_ids = item.get("source_evidence_ids") or item.get("evidence_ids") or []
    source = str(item.get("source") or "").strip()
    if not source:
        source = f"structured guidance metric={guidance_metric or kind} period={period_raw or 'unspecified'}"
        if item.get("commitment_id"):
            source += f" commitment={item['commitment_id']}"
    start_year = item.get("start_year")
    try:
        start_year_int = int(start_year) if start_year is not None else period_year
    except (TypeError, ValueError):
        start_year_int = period_year
    return {
        "kind": kind,
        "segment": str(segment) if segment is not None else None,
        "currency": _normalise_currency(item.get("currency")),
        "unit": unit,
        "basis": basis_raw or None,
        "accounting_basis": accounting_basis,
        "period_year": period_year,
        "start_year": start_year_int,
        "payload_kind": payload_kind,
        "payload": payload,
        "source": source,
        "evidence_ids": sorted({str(eid) for eid in evidence_ids if str(eid)}) if isinstance(evidence_ids, list) else [],
        "origin": origin,
        "guidance_metric": guidance_metric,
        "_invalid_reason": invalid_reason,
        "base_value": item.get("base_value"),
        "is_forward": origin == "structured_by_metric" or status_raw == "pending",
        "is_historical": status_raw in {"met", "missed"},
    }


def _walk_structured(obj, out: list[dict], depth: int = 0) -> None:
    if depth > 6:
        return
    if isinstance(obj, list):
        for item in obj:
            if isinstance(item, dict):
                candidate = _structured_candidate(item, None, "structured_forward_guidance")
                if candidate is not None:
                    out.append(candidate)
                else:
                    _walk_structured(item, out, depth + 1)
        return
    if not isinstance(obj, dict):
        return
    for key in ("by_metric", "forward_guidance_by_metric"):
        by_metric = obj.get(key)
        if isinstance(by_metric, dict):
            for metric, entry in sorted(by_metric.items()):
                if isinstance(entry, dict):
                    candidate = _structured_candidate(entry, metric, "structured_by_metric")
                    if candidate is not None:
                        out.append(candidate)
    commitments = obj.get("commitments")
    if isinstance(commitments, list):
        for item in commitments:
            if isinstance(item, dict):
                candidate = _structured_candidate(item, None, "structured_commitments")
                if candidate is not None:
                    out.append(candidate)
    if obj.get("forward_guidance") is not None:
        _walk_forward_value(obj["forward_guidance"], out, depth + 1)
    for key in ("management_guidance", "structured_guidance"):
        nested = obj.get(key)
        if isinstance(nested, (dict, list)):
            _walk_structured(nested, out, depth + 1)


def _walk_forward_value(value, out: list[dict], depth: int = 0) -> None:
    if depth > 6:
        return
    if isinstance(value, list):
        _walk_structured(value, out, depth + 1)
        return
    if not isinstance(value, dict):
        return
    if any(key in value for key in ("by_metric", "forward_guidance_by_metric", "commitments", "forward_guidance", "management_guidance", "structured_guidance")):
        _walk_structured(value, out, depth + 1)
        return
    if value.get("metric") is not None or value.get("kind") is not None:
        candidate = _structured_candidate(value, None, "structured_forward_guidance")
        if candidate is not None:
            out.append(candidate)
        return
    for key, entry in sorted(value.items()):
        if not isinstance(entry, dict):
            continue
        if isinstance(entry.get("segments"), dict):
            inherited = {k: v for k, v in entry.items() if k != "segments"}
            for segment_name, sub_entry in sorted(entry["segments"].items()):
                if isinstance(sub_entry, dict):
                    candidate = _structured_candidate({**inherited, **sub_entry, "segment": segment_name}, key, "structured_forward_guidance")
                    if candidate is not None:
                        out.append(candidate)
        else:
            candidate = _structured_candidate(entry, key, "structured_forward_guidance")
            if candidate is not None:
                out.append(candidate)


def _guidance_values_close(left: float, right: float, kind: str) -> bool:
    if kind in _RATE_KINDS or kind in _RATIO_KINDS or kind in _GUIDANCE_RATE_KINDS_EXTRA or kind.endswith("_growth"):
        return abs(float(left) - float(right)) <= 0.005000001
    denominator = max(abs(float(left)), abs(float(right)), 1e-12)
    return abs(float(left) - float(right)) / denominator <= 0.01


def _structured_normalized_entries(forward_guidance) -> tuple[list[dict], list[str]]:
    candidates: list[dict] = []
    for source in _source_list(forward_guidance):
        _walk_structured(source, candidates)
    grouped: dict[tuple, list[dict]] = {}
    for candidate in candidates:
        # by_metric entries omit basis; structured commitments default to reported basis. Treat
        # an unspecified basis as reported only for grouping identical guidance observations, so
        # a quarterly by_metric duplicate cannot pose as a separate annual anchor group.
        basis_norm = "fx_neutral" if candidate["kind"] == "fx_neutral_growth" else (candidate.get("basis") or "reported")
        key = (
            candidate["kind"],
            _slug_key(candidate.get("segment")),
            candidate.get("currency"),
            basis_norm,
            candidate.get("accounting_basis") or "",
        )
        grouped.setdefault(key, []).append(candidate)
    entries: list[dict] = []
    limitations: list[str] = []
    quarterly_excluded = 0
    for key in sorted(grouped, key=lambda item: (item[0], item[1], item[2] or "", item[3], item[4])):
        group = grouped[key]
        kind = key[0]
        # Quarterly observations cannot anchor an annual forecast. When annual candidates exist for
        # the same group, drop the quarterly ones so they neither cause false ambiguity nor mark the
        # annual path invalid; a pure-quarterly group is retained as an explicit refusal below.
        annual_group = [candidate for candidate in group if candidate.get("_invalid_reason") != "guidance_period_quarterly"]
        if annual_group and len(annual_group) != len(group):
            quarterly_excluded += len(group) - len(annual_group)
            group = annual_group
        # When forward (pending / by_metric) candidates exist, historical evaluated
        # (met/missed) commitments for the same metric are accuracy evidence, not
        # forecast anchors: they are pruned so a single forward year is not merged into
        # a stale multi-year path that then fails horizon coverage. Unknown-status
        # candidates are kept (they may be the forward anchor), so genuine conflicts
        # between a by_metric summary and a commitment still refuse as ambiguous.
        forward_group = [candidate for candidate in group if candidate.get("is_forward")]
        active_group = [candidate for candidate in group if candidate.get("is_forward") or not candidate.get("is_historical")] if forward_group else group
        invalid_reasons = sorted({str(candidate["_invalid_reason"]) for candidate in active_group if candidate.get("_invalid_reason")})
        ambiguous = False
        year_values: dict[int, float] = {}
        values_list: list[float] | None = None
        values_start_year: int | None = None
        growth_rates: list[float] | None = None
        scalars: list[tuple[float, int | None]] = []
        for candidate in active_group:
            if candidate.get("_invalid_reason"):
                continue
            payload_kind, payload = candidate.get("payload_kind"), candidate.get("payload")
            if payload_kind == "year_values" and isinstance(payload, dict):
                for year_int, number in payload.items():
                    if year_int in year_values and not _guidance_values_close(year_values[year_int], float(number), kind):
                        ambiguous = True
                    year_values.setdefault(year_int, float(number))
            elif payload_kind == "values" and isinstance(payload, list):
                converted = [float(number) for number in payload]
                if values_list is None:
                    values_list, values_start_year = converted, candidate.get("start_year")
                elif [round(number, 10) for number in converted] != [round(number, 10) for number in values_list]:
                    prefix = len(values_list) <= len(converted) and all(_guidance_values_close(left, right, kind) for left, right in zip(values_list, converted, strict=False))
                    reverse_prefix = len(converted) < len(values_list) and all(_guidance_values_close(left, right, kind) for left, right in zip(converted, values_list, strict=False))
                    if prefix:
                        values_list = converted
                    elif not reverse_prefix:
                        ambiguous = True
            elif payload_kind == "growth_rates" and isinstance(payload, list):
                converted = [float(number) for number in payload]
                if growth_rates is None:
                    growth_rates = converted
                elif [round(number, 10) for number in converted] != [round(number, 10) for number in growth_rates]:
                    ambiguous = True
            elif payload_kind == "value" and payload is not None:
                scalars.append((float(payload), candidate.get("period_year")))
                if candidate.get("period_year") is not None:
                    year_int = int(candidate["period_year"])
                    if year_int in year_values and not _guidance_values_close(year_values[year_int], float(payload), kind):
                        ambiguous = True
                    year_values.setdefault(year_int, float(payload))
        if scalars:
            distinct = []
            for scalar_value, _py in scalars:
                if not any(_guidance_values_close(scalar_value, existing, kind) for existing in distinct):
                    distinct.append(scalar_value)
            if len(distinct) > 1 and not year_values:
                ambiguous = True
        if ambiguous:
            invalid_reasons = sorted(set([*invalid_reasons, "ambiguous_forward_path"]))
        segment = next((candidate.get("segment") for candidate in group if candidate.get("segment")), None)
        source = "; ".join(sorted({str(candidate.get("source") or "") for candidate in active_group if candidate.get("source")}))
        evidence_ids = sorted({eid for candidate in active_group for eid in candidate.get("evidence_ids") or []})
        entry: dict = {
            "kind": kind,
            "segment": segment,
            "status": "invalid" if invalid_reasons else "validated",
            "source": source,
            "currency": key[2],
            "unit": next((candidate.get("unit") for candidate in active_group if candidate.get("unit")), None),
            "evidence_ids": evidence_ids,
            "_origin": "structured",
            "_guidance_metric": next((candidate.get("guidance_metric") for candidate in active_group if candidate.get("guidance_metric")), kind),
            "_invalid_reason": invalid_reasons[0] if invalid_reasons else None,
        }
        if year_values and values_list:
            start = values_start_year or min(year_values)
            for offset, number in enumerate(values_list):
                year_int = start + offset
                if year_int in year_values and not _guidance_values_close(year_values[year_int], number, kind):
                    entry["status"] = "invalid"
                    entry["_invalid_reason"] = "ambiguous_forward_path"
            year_values = dict(sorted(year_values.items()))
            entry["year_values"] = year_values
            entry["period_year"] = min(year_values)
            entry["start_year"] = min(year_values)
        elif year_values:
            if len(year_values) == 1 and values_list is None and growth_rates is None:
                only_year, only_value = next(iter(sorted(year_values.items())))
                entry["value"] = only_value
                entry["period_year"] = only_year
                entry["_single_period"] = True
            else:
                entry["year_values"] = dict(sorted(year_values.items()))
                entry["period_year"] = min(year_values)
                entry["start_year"] = min(year_values)
            if values_list is not None:
                entry["values"] = values_list
                if values_start_year is not None:
                    entry["start_year"] = values_start_year
        elif values_list is not None:
            entry["values"] = values_list
            if values_start_year is not None:
                entry["start_year"] = values_start_year
                entry["period_year"] = values_start_year
        elif growth_rates is not None:
            entry["growth_rates"] = growth_rates
            base_value = next((candidate.get("base_value") for candidate in active_group if candidate.get("base_value") is not None), None)
            if base_value is not None:
                entry["base_value"] = base_value
        elif scalars:
            entry["value"] = scalars[0][0]
            period_years = [py for _v, py in scalars if py is not None]
            if period_years:
                entry["period_year"] = min(period_years)
                entry["start_year"] = min(period_years)
            entry["_single_period"] = True
        if entry["status"] != "validated" and invalid_reasons:
            limitations.append(f"structured guidance for {kind} in {segment or 'consolidated'} was refused ({entry.get('_invalid_reason')}); it is not used as a forecast anchor")
        entries.append(entry)
    if quarterly_excluded:
        limitations.append(f"{quarterly_excluded} quarterly guidance observation(s) were retained for disclosure/reporting but excluded from annual forecast anchors")
    return entries, dedupe(limitations)


def _dedupe_forward_entries(entries: list[dict]) -> list[dict]:
    deduped: list[dict] = []
    signatures: dict[tuple, int] = {}
    for entry in entries:
        if isinstance(entry.get("year_values"), dict):
            signature = ("year_values", tuple(sorted((int(y), float(v)) for y, v in entry["year_values"].items())))
        elif isinstance(entry.get("values"), list):
            signature = ("values", tuple(float(v) for v in entry["values"]), entry.get("start_year"))
        elif isinstance(entry.get("growth_rates"), list):
            signature = ("growth_rates", tuple(float(v) for v in entry["growth_rates"]))
        elif entry.get("value") is not None:
            signature = ("value", float(entry["value"]))
        else:
            signature = ("other", id(entry))
        signature = (*signature, _slug_key(entry.get("segment")), entry.get("currency"))
        if signature in signatures:
            existing = deduped[signatures[signature]]
            existing["evidence_ids"] = sorted({str(eid) for eid in (existing.get("evidence_ids") or []) if str(eid)} | {str(eid) for eid in (entry.get("evidence_ids") or []) if str(eid)})
            sources = {str(existing.get("source") or "").strip(), str(entry.get("source") or "").strip()}
            existing["source"] = "; ".join(sorted(source for source in sources if source))
            if str(entry.get("status") or "").lower() == "validated":
                existing["status"] = "validated"
                if existing.get("_invalid_reason") == entry.get("_invalid_reason"):
                    existing["_invalid_reason"] = None
            continue
        signatures[signature] = len(deduped)
        deduped.append(dict(entry))
    return deduped


def _forward_entries(forward_guidance, kind: str, segment: str | None, segment_count: int) -> list[dict]:
    if not isinstance(forward_guidance, dict):
        return []
    entries: list[dict] = []
    for source in _source_list(forward_guidance):
        entries.extend(_legacy_forward_entries(source, kind, segment, segment_count))
    structured_entries, _limitations = _structured_normalized_entries(forward_guidance)
    for entry in structured_entries:
        if entry.get("kind") != kind:
            continue
        if not _segment_entry_matches(entry, segment, segment_count):
            continue
        entries.append(dict(entry))
    return _dedupe_forward_entries(entries)


def _legacy_forward_entries(forward_guidance, kind: str, segment: str | None, segment_count: int) -> list[dict]:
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
    return _same_segment(str(left), str(right))


def _entry_period_year_refusal(entry: dict, start_year: int, *, kind: str, **context) -> dict | None:
    """Refuse a single-value forward path whose explicit period year does not match year 1."""
    period_year = entry.get("period_year")
    if period_year is None or entry.get("value") is None or entry.get("values") or entry.get("year_values"):
        return None
    try:
        period_year_int = int(period_year)
    except (TypeError, ValueError):
        return None
    if period_year_int == start_year:
        return None
    return _refusal(
        "guidance_period_misaligned",
        f"forward {kind} guidance period year {period_year_int} does not align with forecast year 1 ({start_year}); stale or gap guidance is refused",
        stage="forecast",
        kind=kind,
        **context,
    )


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
        invalid_reason = str(entry.get("_invalid_reason") or "forward_path_not_validated")
        return None, _refusal(
            invalid_reason,
            f"forward {kind} path must carry status='validated' and a non-empty source (got status={status or 'missing'!r}; structured-guidance reason={invalid_reason})",
            stage="forecast",
            pair_id=pair.get("pair_id"),
            factor=factor,
            kind=kind,
        )
    period_refusal = _entry_period_year_refusal(entry, start_year, kind=kind, pair_id=pair.get("pair_id"), factor=factor)
    if period_refusal is not None:
        return None, period_refusal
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
    if kind in {"arpu", "arm", "price"}:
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
    return _entry_series(entry, horizon, start_year, base_value=current_value, allow_growth_rates=True)


def _series_from_entry(entry: dict, horizon: int, start_year: int) -> tuple[list[float] | None, str | None]:
    """Resolve an explicit forward value series from a guidance entry."""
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
    if entry.get("value") is not None:
        return [float(entry["value"])] * horizon, None
    return None, "forward_path_values_missing"


def _entry_series(
    entry: dict,
    horizon: int,
    start_year: int,
    *,
    base_value=None,
    allow_growth_rates: bool = False,
) -> tuple[list[float] | None, str | None]:
    if allow_growth_rates and isinstance(entry.get("growth_rates"), list):
        base = _num(entry.get("base_value"))
        if base is None:
            base = _num(base_value)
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
    return _series_from_entry(entry, horizon, start_year)


def _growth_result(
    *,
    rates: list[float],
    basis_rows: list[dict],
    basis_kind: str,
    confidence: str,
    source: str,
    evidence_ids,
    limitations: list[str],
    base_revenue: float,
    base_year: int,
    currency: str | None,
    provenance: dict | None = None,
    segment=None,
    segments=None,
) -> dict:
    revenue_provenance = {
        "basis_kind": basis_kind,
        "confidence": confidence,
        "source": source or None,
        "evidence_ids": sorted({str(eid) for eid in evidence_ids or [] if str(eid)}),
    }
    if provenance:
        revenue_provenance.update(provenance)
    return {
        "available": True,
        "revenue_growth": [round(float(value), 10) for value in rates],
        "basis": basis_rows,
        "basis_kind": basis_kind,
        "refusals": [],
        "limitations": dedupe(limitations),
        "pair_id": None,
        "pair_ids": [],
        "segment": segment,
        "segments": segments,
        "base_revenue": round(base_revenue, 6),
        "base_year": base_year,
        "currency": currency,
        "evidence_ids": sorted({str(eid) for eid in evidence_ids or [] if str(eid)}),
        "operating_margin": [],
        "ebit_margin": [],
        "margin_basis": [],
        "margin_basis_kind": None,
        "margin_source_kind": None,
        "margin_confidence": None,
        "source_kind": basis_kind,
        "revenue_source_kind": basis_kind,
        "confidence": confidence,
        "provenance": {"revenue": revenue_provenance, "margin": None},
    }


def _component_basis_kind(component: dict | None, legacy_kind: str = "growth") -> str:
    if component and component.get("origin") == "structured":
        return "structured_guidance"
    return legacy_kind


def _resolve_structured_entry_values(entry: dict, horizon: int, start_year: int, kind: str) -> tuple[list[float] | None, dict | None]:
    status = str(entry.get("status") or "").strip().lower()
    source = str(entry.get("source") or "").strip()
    if status != "validated" or not source:
        invalid_reason = str(entry.get("_invalid_reason") or "forward_path_not_validated")
        return None, _refusal(
            invalid_reason,
            f"forward {kind} guidance must be comparable and validated (got status={status or 'missing'!r}; reason={invalid_reason})",
            stage="forecast",
            kind=kind,
            factor="growth",
            segment=entry.get("segment"),
        )
    period_refusal = _entry_period_year_refusal(entry, start_year, kind=kind, factor="growth", segment=entry.get("segment"))
    if period_refusal is not None:
        return None, period_refusal
    try:
        values, problem = _growth_values(entry, horizon, start_year)
    except (TypeError, ValueError):
        values, problem = None, "forward_path_invalid"
    if values is None:
        return None, _refusal(problem or "forward_path_invalid", f"forward {kind} guidance could not be resolved", stage="forecast", kind=kind, factor="growth", segment=entry.get("segment"))
    return [float(value) for value in values], None


_SUBSEQUENT_TERMINAL_GROWTH = 0.03


def _clean_rate(value, *, fallback: float | None = None) -> float | None:
    try:
        rate = float(value)
    except (TypeError, ValueError):
        return fallback
    if not math.isfinite(rate) or rate <= -0.9 or rate > 2.0:
        return fallback
    return rate


def _fill_subsequent_rates(
    *,
    first_rate: float,
    count: int,
    start_offset: int,
    horizon: int,
    subsequent_growth: list[float] | None,
    start_year: int,
) -> tuple[list[float], list[dict], str]:
    """Rates for years not covered by a single-period guidance observation.

    Uses the independent baseline assumption path when available (the AI/fallback path
    that existed before guidance was applied). Only when no independent path is supplied
    does it apply an explicit damped fade toward terminal growth. A single annual guidance
    observation is never broadcast unchanged across the horizon.
    """
    supplied: list[float] = []
    if isinstance(subsequent_growth, (list, tuple)):
        supplied = [rate for rate in (_clean_rate(value) for value in subsequent_growth) if rate is not None]
    rates: list[float] = []
    basis: list[dict] = []
    source = "independent_assumption_path" if len(supplied) >= start_offset + count else "damped_fade_to_terminal_growth"
    previous = float(first_rate)
    target = _SUBSEQUENT_TERMINAL_GROWTH
    for offset in range(start_offset, start_offset + count):
        from_supplied = offset < len(supplied)
        if from_supplied:
            rate = supplied[offset]
        else:
            # Halve the distance to the terminal rate each year (never a constant broadcast).
            previous = target + (previous - target) * 0.5
            rate = previous
        rates.append(round(float(rate), 10))
        basis.append(
            {
                "year": start_year + offset,
                "growth": round(float(rate), 10),
                "growth_kind": "independent_subsequent_assumption" if from_supplied else "damped_fade_to_terminal_growth",
                "source": "independent baseline forecast path (not guidance)" if from_supplied else "explicit damped fade to 3% terminal growth (no later-year guidance)",
            }
        )
    return rates, basis, source


def _growth_forecast(
    drivers: dict,
    history: list[dict],
    horizon: int,
    forward_guidance,
    limitations: list[str],
    *,
    base_revenue_override: float | None = None,
    base_year_override: int | None = None,
    subsequent_growth: list[float] | None = None,
) -> tuple[dict | None, dict | None]:
    limitations = list(limitations)
    base = _growth_base(drivers, history)
    if base is None:
        if base_revenue_override is not None and base_year_override is not None:
            base = (float(base_revenue_override), int(base_year_override), None)
        else:
            return None, _refusal("base_revenue_unavailable", "a growth-based forecast requires historical revenue or a validated revenue driver to anchor the path", stage="forecast")
    base_revenue, base_year, base_currency = base
    history_base_revenue = float(base_revenue)
    if base_revenue_override is not None and float(base_revenue_override) > 0:
        override = float(base_revenue_override)
        ratio = override / history_base_revenue if history_base_revenue > 0 else 0.0
        if 0.2 <= ratio <= 5.0:
            base_revenue = override
            if abs(ratio - 1.0) > 0.02:
                limitations.append(
                    f"revenue-level guidance baseline reconciled to current reported/TTM revenue {override:,.1f} instead of historical fiscal-year revenue {history_base_revenue:,.1f} (ratio {ratio:.3f}) to avoid applying annual guidance growth to a stale base"
                )
        else:
            limitations.append(f"current reported revenue {override:,.1f} differs from historical base {history_base_revenue:,.1f} by x{ratio:.2f}; baseline override refused as scale-inconsistent")
    if base_year_override is not None and int(base_year_override) != base_year:
        base_year = int(base_year_override)
    base = (base_revenue, base_year, base_currency)
    start_year = base_year + 1

    reported, reported_refusal = _resolve_growth_component(forward_guidance, "revenue_growth", horizon, start_year)
    if reported is not None:
        rates = [float(value) for value in reported["values"]]
        basis_kind = _component_basis_kind(reported)
        source = reported["source"]
        basis_rows = [{"year": start_year + offset, "growth": round(rate, 10), "growth_kind": "revenue_growth", "source": source} for offset, rate in enumerate(rates)]
        limitations.append("revenue growth is sourced from validated forward revenue-growth guidance; forward volume/price values are not fabricated and historical trends are not extrapolated")
        if reported.get("single_period") and horizon > 1:
            first = rates[0]
            filled, sub_basis, sub_source = _fill_subsequent_rates(
                first_rate=first,
                count=horizon - 1,
                start_offset=1,
                horizon=horizon,
                subsequent_growth=subsequent_growth,
                start_year=start_year,
            )
            rates = [first, *filled]
            basis_rows = [basis_rows[0], *sub_basis]
            limitations.append(f"single-period revenue-growth guidance applies to forecast year {start_year} only; later years use the {sub_source.replace('_', ' ')}")
        return (
            _growth_result(
                rates=rates,
                basis_rows=basis_rows,
                basis_kind=basis_kind,
                confidence="medium" if basis_kind == "structured_guidance" else "high",
                source=source,
                evidence_ids=reported["evidence_ids"],
                limitations=limitations,
                base_revenue=base_revenue,
                base_year=base_year,
                currency=base_currency,
                provenance={"growth_kind": "revenue_growth", "origin": reported.get("origin"), "guidance_metric": reported.get("guidance_metric")},
            ),
            None,
        )

    neutral, neutral_refusal = _resolve_growth_component(forward_guidance, "fx_neutral_growth", horizon, start_year)
    if neutral is not None:
        fx, fx_refusal = _resolve_growth_component(forward_guidance, "fx", horizon, start_year)
        if fx_refusal is not None:
            return None, fx_refusal
        basis_kind = _component_basis_kind(neutral)
        if fx is not None:
            rates = [round((1.0 + float(neutral_rate)) * (1.0 + float(fx_rate)) - 1.0, 10) for neutral_rate, fx_rate in zip(neutral["values"], fx["values"], strict=True)]
            growth_kind = "fx_neutral_growth+fx"
            source = f"fx_neutral_growth: {neutral['source']}; fx: {fx['source']}"
            evidence_ids = set(neutral["evidence_ids"]) | set(fx["evidence_ids"])
            limitations.append("revenue growth combines validated FX-neutral forward growth with a separately validated FX effect; no component is fabricated")
        else:
            rates = [float(value) for value in neutral["values"]]
            growth_kind = "fx_neutral_growth"
            source = neutral["source"]
            evidence_ids = set(neutral["evidence_ids"])
            limitations.append("revenue growth is sourced from validated FX-neutral forward growth; no FX effect was supplied, so zero FX is not assumed as a sourced component")
        basis_rows = [{"year": start_year + offset, "growth": round(rate, 10), "growth_kind": growth_kind, "source": source} for offset, rate in enumerate(rates)]
        if neutral.get("single_period") and horizon > 1:
            filled, sub_basis, sub_source = _fill_subsequent_rates(first_rate=rates[0], count=horizon - 1, start_offset=1, horizon=horizon, subsequent_growth=subsequent_growth, start_year=start_year)
            rates = [rates[0], *filled]
            basis_rows = [basis_rows[0], *sub_basis]
            limitations.append(f"single-period FX-neutral growth applies to forecast year {start_year} only; later years use the {sub_source.replace('_', ' ')}")
        return (
            _growth_result(
                rates=rates,
                basis_rows=basis_rows,
                basis_kind=basis_kind,
                confidence="medium" if basis_kind == "structured_guidance" else "high",
                source=source,
                evidence_ids=evidence_ids,
                limitations=limitations,
                base_revenue=base_revenue,
                base_year=base_year,
                currency=base_currency,
                provenance={"growth_kind": growth_kind, "origin": neutral.get("origin"), "guidance_metric": neutral.get("guidance_metric")},
            ),
            None,
        )

    first_refusal: dict | None = None
    for helper in (_revenue_level_guidance_forecast, _segment_guidance_forecast, _kpi_growth_guidance_forecast):
        result, refusal = helper(drivers, history, horizon, forward_guidance, limitations, base, subsequent_growth=subsequent_growth)
        if result is not None:
            return result, None
        if first_refusal is None and refusal is not None:
            first_refusal = refusal
    searched_keys = sorted(forward_guidance) if isinstance(forward_guidance, dict) else []
    return None, reported_refusal or neutral_refusal or first_refusal or _refusal(
        "missing_forward_growth_basis",
        f"no validated forward revenue_growth, fx_neutral_growth, revenue-level, segment or KPI growth basis is available (forward_guidance keys: {searched_keys}); forward growth, volume and price are not fabricated",
        stage="forecast",
    )


def _reconcile_level_base_scale(base_revenue: float, first_level: float) -> tuple[float, float]:
    """Effective base for a revenue-level conversion.

    History revenue may be expressed in millions/thousands while guidance levels are
    absolute currency. Only when the direct ratio is implausible as a one-year move
    (outside [0.1, 10]x) is the closest monetary scale (1/1e3/1e6/1e9) whose ratio lies
    in [0.2, 5]x adopted, so a scale-unit mismatch is not mistaken for hyper-growth.
    """
    if base_revenue <= 0 or first_level <= 0 or not math.isfinite(first_level):
        return float(base_revenue), 1.0
    direct_ratio = float(first_level) / float(base_revenue)
    if 0.1 <= direct_ratio <= 10.0:
        return float(base_revenue), 1.0
    best: tuple[float, float] | None = None
    for factor in _MONETARY_SCALES:
        if factor == 1.0:
            continue
        ratio = float(first_level) / (float(base_revenue) * factor)
        if 0.2 <= ratio <= 5.0:
            distance = abs(math.log(ratio)) if ratio > 0 else math.inf
            if best is None or distance < best[0]:
                best = (distance, factor)
    if best is None:
        return float(base_revenue), 1.0
    return float(base_revenue) * best[1], best[1]


def _revenue_level_guidance_forecast(
    drivers: dict, history: list[dict], horizon: int, forward_guidance, limitations: list[str], base, *, subsequent_growth: list[float] | None = None
) -> tuple[dict | None, dict | None]:
    entries = _forward_entries(forward_guidance, "revenue", None, 1)
    if not entries:
        return None, None
    if len(entries) > 1:
        return None, _refusal("ambiguous_forward_path", "multiple forward revenue-level guidance paths match the consolidated forecast", stage="forecast", kind="revenue", factor="growth")
    entry = entries[0]
    status = str(entry.get("status") or "").strip().lower()
    source = str(entry.get("source") or "").strip()
    if status != "validated" or not source:
        invalid_reason = str(entry.get("_invalid_reason") or "forward_path_not_validated")
        return None, _refusal(invalid_reason, f"forward revenue-level guidance must be comparable and validated (reason={invalid_reason})", stage="forecast", kind="revenue", factor="growth")
    base_revenue, base_year, base_currency = base
    start_year = base_year + 1
    guidance_currency = _normalise_currency(entry.get("currency"))
    if guidance_currency is not None and base_currency is not None and guidance_currency != base_currency:
        return None, _refusal(
            "forward_path_currency_mismatch",
            f"forward revenue guidance currency {guidance_currency} does not match the base revenue currency {base_currency}",
            stage="forecast",
            kind="revenue",
            factor="growth",
        )
    normalise = _guidance_value_normalizer("revenue", entry.get("unit"), entry)
    levels: list[float] = []
    period_year = entry.get("period_year")
    extrapolated = False
    if isinstance(entry.get("year_values"), dict) and entry["year_values"]:
        mapping = entry["year_values"]
        ordered_years = []
        for key in mapping:
            try:
                ordered_years.append(int(key))
            except (TypeError, ValueError):
                continue
        ordered_years.sort()
        if start_year not in ordered_years:
            return None, _refusal("forward_path_missing_year", f"forward revenue-level guidance does not cover forecast year {start_year}", stage="forecast", kind="revenue", factor="growth")
        _last_guided = max(ordered_years)
        _missing_internal = [y for y in range(start_year, _last_guided + 1) if y not in mapping and str(y) not in mapping]
        if _missing_internal:
            return None, _refusal(
                "forward_path_internal_gap",
                f"forward revenue-level guidance has an internal gap for forecast year(s) {_missing_internal}; partial paths with internal gaps are refused rather than mislabeled",
                stage="forecast",
                kind="revenue",
                factor="growth",
            )
        for offset in range(horizon):
            year = start_year + offset
            raw = mapping.get(year, mapping.get(str(year)))
            if raw is None:
                extrapolated = True
                break
            converted = normalise(raw)
            if converted is None:
                return None, _refusal("guidance_values_invalid", "forward revenue-level guidance contains a non-numeric value", stage="forecast", kind="revenue", factor="growth")
            levels.append(float(converted))
    elif isinstance(entry.get("values"), list) and entry["values"]:
        entry_start = int(entry.get("start_year") or start_year)
        if entry_start > start_year:
            return None, _refusal("forward_path_starts_after_forecast_year_1", "forward revenue-level guidance starts after forecast year 1", stage="forecast", kind="revenue", factor="growth")
        offset = start_year - entry_start
        raw_values = entry["values"][offset : offset + horizon]
        if len(raw_values) < horizon:
            return None, _refusal("forward_path_too_short", "forward revenue-level guidance does not cover the forecast horizon", stage="forecast", kind="revenue", factor="growth")
        for raw in raw_values:
            converted = normalise(raw)
            if converted is None:
                return None, _refusal("guidance_values_invalid", "forward revenue-level guidance contains a non-numeric value", stage="forecast", kind="revenue", factor="growth")
            levels.append(float(converted))
    elif entry.get("value") is not None:
        if period_year is not None:
            try:
                period_year_int = int(period_year)
            except (TypeError, ValueError):
                period_year_int = None
            if period_year_int is not None and period_year_int != start_year:
                return None, _refusal(
                    "guidance_period_misaligned",
                    f"forward revenue guidance period year {period_year_int} does not align with forecast year 1 ({start_year})",
                    stage="forecast",
                    kind="revenue",
                    factor="growth",
                )
        converted = normalise(entry["value"])
        if converted is None:
            return None, _refusal("guidance_values_invalid", "forward revenue-level guidance contains a non-numeric value", stage="forecast", kind="revenue", factor="growth")
        effective_base, base_scale_factor = _reconcile_level_base_scale(float(base_revenue), float(converted))
        first_growth = float(converted) / effective_base - 1.0
        if not math.isfinite(first_growth) or first_growth <= -1.0 or first_growth > 10.0:
            return None, _refusal(
                "forward_growth_rate_invalid", "forward revenue-level guidance implies an implausible year-1 growth rate against base revenue", stage="forecast", kind="revenue", factor="growth"
            )
        rates = [round(first_growth, 10)]
        basis_rows = [{"year": start_year, "growth": rates[0], "growth_kind": "revenue_level_guidance", "source": source}]
        basis_kind = "structured_guidance" if entry.get("_origin") == "structured" else "growth"
        local_limitations = list(limitations)
        if horizon > 1:
            filled, sub_basis, sub_source = _fill_subsequent_rates(
                first_rate=first_growth,
                count=horizon - 1,
                start_offset=1,
                horizon=horizon,
                subsequent_growth=subsequent_growth,
                start_year=start_year,
            )
            rates = [*rates, *filled]
            basis_rows = [*basis_rows, *sub_basis]
            local_limitations.append(
                f"single-period revenue-level guidance applies only to forecast year {start_year}; later years use the {sub_source.replace('_', ' ')} rather than broadcasting the guidance growth rate"
            )
        else:
            local_limitations.append("revenue growth is derived from forward revenue-level guidance converted against the reconciled current revenue baseline")
        if base_scale_factor != 1.0:
            local_limitations.append(f"base revenue was scale-reconciled by x{base_scale_factor:g} to the guidance level magnitude (history and guidance use different monetary scales)")
        return (
            _growth_result(
                rates=rates,
                basis_rows=basis_rows,
                basis_kind=basis_kind,
                confidence="medium" if basis_kind == "structured_guidance" else "high",
                source=source,
                evidence_ids=entry.get("evidence_ids") or [],
                limitations=local_limitations,
                base_revenue=base_revenue,
                base_year=base_year,
                currency=guidance_currency or base_currency,
                provenance={
                    "growth_kind": "revenue_level_guidance",
                    "origin": entry.get("_origin") or "legacy",
                    "guidance_metric": entry.get("_guidance_metric") or "revenue",
                    "levels": [float(converted)],
                    "base_scale_factor": base_scale_factor,
                    "single_period_year": start_year,
                },
            ),
            None,
        )
    else:
        return None, _refusal("forward_path_values_missing", "forward revenue-level guidance carries no usable level values", stage="forecast", kind="revenue", factor="growth")
    rates = []
    basis_rows: list[dict] = []
    effective_base, base_scale_factor = _reconcile_level_base_scale(float(base_revenue), float(levels[0]))
    previous = effective_base
    for offset, level in enumerate(levels):
        if not math.isfinite(level) or level <= 0:
            return None, _refusal("forward_path_nonpositive", "forward revenue-level guidance contains a nonpositive level", stage="forecast", kind="revenue", factor="growth")
        growth = level / previous - 1.0
        if not math.isfinite(growth) or growth <= -1.0 or growth > 10.0:
            return None, _refusal(
                "forward_growth_rate_invalid", "forward revenue-level guidance implies an implausible growth rate against the prior-year level", stage="forecast", kind="revenue", factor="growth"
            )
        rates.append(round(growth, 10))
        basis_rows.append({"year": start_year + offset, "growth": rates[-1], "growth_kind": "revenue_level_guidance", "source": source})
        previous = level
    if extrapolated:
        # Uncovered years use the independent baseline path or an explicit damped fade,
        # never a constant extrapolation of the last guided growth rate.
        filled, sub_basis, sub_source = _fill_subsequent_rates(
            first_rate=rates[-1],
            count=horizon - len(rates),
            start_offset=len(rates),
            horizon=horizon,
            subsequent_growth=subsequent_growth,
            start_year=start_year,
        )
        rates = [*rates, *filled]
        basis_rows = [*basis_rows, *sub_basis]
        coverage_note = f"guidance covers only part of the forecast horizon: years beyond the last guided annual level use the {sub_source.replace('_', ' ')}"
    else:
        coverage_note = (
            "revenue growth is derived from forward revenue-level guidance converted year by year against base/prior-year revenue; range midpoints are used only where both bounds were supplied"
        )
    basis_kind = "structured_guidance" if entry.get("_origin") == "structured" else "growth"
    local_limitations = list(limitations)
    local_limitations.append(coverage_note)
    if base_scale_factor != 1.0:
        local_limitations.append(f"base revenue was scale-reconciled by x{base_scale_factor:g} to the guidance level magnitude (history and guidance use different monetary scales)")
    return (
        _growth_result(
            rates=rates,
            basis_rows=basis_rows,
            basis_kind=basis_kind,
            confidence="medium" if basis_kind == "structured_guidance" else "high",
            source=source,
            evidence_ids=entry.get("evidence_ids") or [],
            limitations=local_limitations,
            base_revenue=base_revenue,
            base_year=base_year,
            currency=guidance_currency or base_currency,
            provenance={
                "growth_kind": "revenue_level_guidance",
                "origin": entry.get("_origin") or "legacy",
                "guidance_metric": entry.get("_guidance_metric") or "revenue",
                "levels": [round(float(level), 6) for level in levels],
                "extrapolation_policy": "independent_subsequent_assumption" if extrapolated else None,
            },
        ),
        None,
    )


def _segment_weights(drivers: dict) -> dict[str, tuple[str, float]]:
    coverage = drivers.get("coverage") or {}
    weights: dict[str, tuple[str, float]] = {}
    total = 0.0
    for row in coverage.get("segments") or []:
        if not isinstance(row, dict):
            continue
        revenue = _num(row.get("revenue"))
        name = str(row.get("segment") or row.get("name") or "").strip()
        if revenue is not None and revenue > 0 and name:
            weights[_segment_key(name)] = (name, float(revenue))
            total += float(revenue)
    if total <= 0:
        return {}
    return {slug: (name, revenue / total) for slug, (name, revenue) in weights.items()}


def _segment_guidance_forecast(
    drivers: dict, history: list[dict], horizon: int, forward_guidance, limitations: list[str], base, *, subsequent_growth: list[float] | None = None
) -> tuple[dict | None, dict | None]:
    structured_entries, _structured_limitations = _structured_normalized_entries(forward_guidance)
    seg_entries = [entry for entry in structured_entries if entry.get("kind") == "segment_revenue_growth"]
    if not seg_entries:
        return None, None
    base_revenue, base_year, base_currency = base
    start_year = base_year + 1
    weights = _segment_weights(drivers)
    if not weights:
        if len(seg_entries) != 1:
            return None, _refusal(
                "segment_guidance_coverage_incomplete",
                "multiple segment revenue-growth guidance paths are available but no segment revenue weights are available to aggregate them",
                stage="forecast",
                kind="segment_revenue_growth",
                factor="growth",
            )
        single_segment = str(seg_entries[0].get("segment") or "").strip()
        if single_segment and not re.fullmatch(r"(total|consolidated|company|enterprise|all\s+segments?)", single_segment, _I):
            return None, _refusal(
                "segment_guidance_coverage_incomplete",
                f"only segment {single_segment!r} revenue-growth guidance is available and no segment revenue weights exist; it cannot be projected onto consolidated revenue",
                stage="forecast",
                kind="segment_revenue_growth",
                factor="growth",
                segment=single_segment,
            )
        values, refusal = _resolve_structured_entry_values(seg_entries[0], horizon, start_year, "segment_revenue_growth")
        if refusal is not None:
            return None, refusal
        source = str(seg_entries[0].get("source") or "")
        basis_rows = [{"year": start_year + offset, "growth": round(rate, 10), "growth_kind": "segment_revenue_growth", "source": source} for offset, rate in enumerate(values)]
        local_limitations = list(limitations)
        local_limitations.append(
            "single-segment revenue-growth guidance is treated as the company-level path because no multi-segment revenue weights are available; segment coverage cannot be assessed"
        )
        return (
            _growth_result(
                rates=values,
                basis_rows=basis_rows,
                basis_kind="segment_guidance",
                confidence="medium",
                source=source,
                evidence_ids=seg_entries[0].get("evidence_ids") or [],
                limitations=local_limitations,
                base_revenue=base_revenue,
                base_year=base_year,
                currency=base_currency,
                provenance={"growth_kind": "segment_revenue_growth", "segment": seg_entries[0].get("segment")},
                segment=seg_entries[0].get("segment"),
            ),
            None,
        )
    by_slug: dict[str, dict] = {}
    for entry in seg_entries:
        slug = _segment_key(entry.get("segment"))
        if slug in by_slug:
            return None, _refusal(
                "ambiguous_forward_path",
                f"multiple segment revenue-growth guidance paths match segment {entry.get('segment')}",
                stage="forecast",
                kind="segment_revenue_growth",
                factor="growth",
                segment=entry.get("segment"),
            )
        by_slug[slug] = entry
    if set(by_slug) != set(weights):
        missing = sorted(set(weights) - set(by_slug))
        extra = sorted(set(by_slug) - set(weights))
        return None, _refusal(
            "segment_guidance_coverage_incomplete",
            f"segment revenue-growth guidance does not cover every revenue-bearing segment (missing={missing} unexpected={extra}); a company-level path is refused",
            stage="forecast",
            kind="segment_revenue_growth",
            factor="growth",
        )
    currencies = {str(entry.get("currency")) for entry in seg_entries if entry.get("currency")}
    if len(currencies) > 1:
        return None, _refusal(
            "forward_path_currency_mismatch",
            f"segment revenue-growth guidance is expressed in multiple currencies: {sorted(currencies)}",
            stage="forecast",
            kind="segment_revenue_growth",
            factor="growth",
        )
    segment_values: dict[str, list[float]] = {}
    evidence_ids: set[str] = set()
    sources: list[str] = []
    for slug, entry in sorted(by_slug.items()):
        values, refusal = _resolve_structured_entry_values(entry, horizon, start_year, "segment_revenue_growth")
        if refusal is not None:
            return None, refusal
        segment_values[slug] = values
        evidence_ids.update(str(eid) for eid in entry.get("evidence_ids") or [] if str(eid))
        sources.append(f"{entry.get('segment')}: {entry.get('source')}")
    rates = []
    for offset in range(horizon):
        rates.append(round(sum(weights[slug][1] * segment_values[slug][offset] for slug in weights), 10))
    source = "; ".join(sources)
    basis_rows = [{"year": start_year + offset, "growth": rates[offset], "growth_kind": "segment_revenue_growth", "source": source} for offset in range(horizon)]
    local_limitations = list(limitations)
    local_limitations.append("company revenue growth is the base-year revenue-weighted sum of complete segment revenue-growth guidance paths; segment shares are held at base-year weights")
    return (
        _growth_result(
            rates=rates,
            basis_rows=basis_rows,
            basis_kind="segment_guidance",
            confidence="medium",
            source=source,
            evidence_ids=evidence_ids,
            limitations=local_limitations,
            base_revenue=base_revenue,
            base_year=base_year,
            currency=next(iter(currencies), base_currency),
            provenance={"growth_kind": "segment_revenue_growth", "segment_weights": {name: round(weight, 10) for name, weight in weights.values()}},
            segments=[weights[slug][0] for slug in sorted(weights)],
        ),
        None,
    )


def _kpi_growth_guidance_forecast(
    drivers: dict, history: list[dict], horizon: int, forward_guidance, limitations: list[str], base, *, subsequent_growth: list[float] | None = None
) -> tuple[dict | None, dict | None]:
    structured_entries, _structured_limitations = _structured_normalized_entries(forward_guidance)
    volume_kinds = {"subscribers_growth", "customers_growth"}
    volume_entries = [entry for entry in structured_entries if entry.get("kind") in volume_kinds]
    price_entries = [entry for entry in structured_entries if entry.get("kind") == "price_growth"]
    arr_entries = [entry for entry in structured_entries if entry.get("kind") == "arr_growth"]
    if not volume_entries and not arr_entries:
        return None, None
    base_revenue, base_year, base_currency = base
    start_year = base_year + 1
    if volume_entries:
        by_segment: dict[str, tuple[dict, dict]] = {}
        for volume_entry in volume_entries:
            slug = _segment_key(volume_entry.get("segment"))
            matching_price = next((entry for entry in price_entries if _segment_key(entry.get("segment")) == slug), None)
            if matching_price is None and slug == "":
                matching_price = next((entry for entry in price_entries if not entry.get("segment")), None)
            if matching_price is not None:
                by_segment[slug] = (volume_entry, matching_price)
        if by_segment:
            weights = _segment_weights(drivers)
            combined: dict[str, list[float]] = {}
            evidence_ids: set[str] = set()
            sources: list[str] = []
            for slug, (volume_entry, price_entry) in sorted(by_segment.items()):
                volume_values, volume_refusal = _resolve_structured_entry_values(volume_entry, horizon, start_year, volume_entry.get("kind") or "volume_growth")
                if volume_refusal is not None:
                    return None, volume_refusal
                price_values, price_refusal = _resolve_structured_entry_values(price_entry, horizon, start_year, "price_growth")
                if price_refusal is not None:
                    return None, price_refusal
                combined[slug] = [round((1.0 + float(v_rate)) * (1.0 + float(p_rate)) - 1.0, 10) for v_rate, p_rate in zip(volume_values, price_values, strict=True)]
                evidence_ids.update(str(eid) for eid in (volume_entry.get("evidence_ids") or []) if str(eid))
                evidence_ids.update(str(eid) for eid in (price_entry.get("evidence_ids") or []) if str(eid))
                sources.append(f"{volume_entry.get('segment') or 'consolidated'}: volume={volume_entry.get('source')}; price={price_entry.get('source')}")
            if len(combined) == 1 and (not weights or "" in combined):
                rates = next(iter(combined.values()))
                segments_value = None
            elif weights and set(combined) == set(weights):
                rates = [round(sum(weights[slug][1] * combined[slug][offset] for slug in weights), 10) for offset in range(horizon)]
                segments_value = [weights[slug][0] for slug in sorted(weights)]
            else:
                return None, _refusal(
                    "segment_guidance_coverage_incomplete",
                    "KPI volume+price growth guidance does not cover every revenue-bearing segment; a company-level path is refused",
                    stage="forecast",
                    kind="subscribers_growth",
                    factor="growth",
                )
            source = "; ".join(sources)
            basis_rows = [{"year": start_year + offset, "growth": rates[offset], "growth_kind": "kpi_growth_combination", "source": source} for offset in range(horizon)]
            local_limitations = list(limitations)
            local_limitations.append("revenue growth combines validated KPI volume growth with validated price/ARPU growth ((1+volume)x(1+price)-1); no volume or price component is fabricated")
            return (
                _growth_result(
                    rates=rates,
                    basis_rows=basis_rows,
                    basis_kind="structured_guidance",
                    confidence="medium",
                    source=source,
                    evidence_ids=evidence_ids,
                    limitations=local_limitations,
                    base_revenue=base_revenue,
                    base_year=base_year,
                    currency=base_currency,
                    provenance={"growth_kind": "kpi_growth_combination"},
                    segments=segments_value,
                ),
                None,
            )
        return None, _refusal(
            "kpi_growth_incomplete",
            "KPI volume growth guidance is available without a matching validated price/ARPU growth path; volume growth alone does not determine revenue growth",
            stage="forecast",
            kind="subscribers_growth",
            factor="growth",
        )
    if arr_entries:
        if len(arr_entries) != 1 or arr_entries[0].get("segment"):
            return None, _refusal(
                "ambiguous_forward_path", "multiple or segment-scoped ARR growth guidance paths cannot be aggregated to a company revenue path", stage="forecast", kind="arr_growth", factor="growth"
            )
        entry = arr_entries[0]
        values, refusal = _resolve_structured_entry_values(entry, horizon, start_year, "arr_growth")
        if refusal is not None:
            return None, refusal
        source = str(entry.get("source") or "")
        basis_rows = [{"year": start_year + offset, "growth": round(rate, 10), "growth_kind": "arr_growth_proxy", "source": source} for offset, rate in enumerate(values)]
        local_limitations = list(limitations)
        local_limitations.append("ARR growth guidance is used as a revenue-growth proxy with low confidence; recognized revenue may differ from ARR growth in timing and definition")
        return (
            _growth_result(
                rates=values,
                basis_rows=basis_rows,
                basis_kind="structured_guidance",
                confidence="low",
                source=source,
                evidence_ids=entry.get("evidence_ids") or [],
                limitations=local_limitations,
                base_revenue=base_revenue,
                base_year=base_year,
                currency=base_currency,
                provenance={"growth_kind": "arr_growth_proxy", "guidance_metric": entry.get("_guidance_metric") or "arr_growth"},
            ),
            None,
        )
    return None, None


# --- historical driver trend (last-resort, damped) -----------------------------------------
#
# A trend path is allowed only from validated drivers with >= 2 comparable annual periods
# sharing one exact definition (kind, segment, unit, currency, basis, period_type,
# currency_basis, accounting_basis). The forecast damps the latest observation toward the
# median (deviation halved each year) and clamps to the observed range widened by 5pp for
# growth (2pp for margins); a single growth observation (from two level periods) is also
# haircut by 25% toward zero. Confidence is always "low" and provenance records every
# observation so the path is auditable — this is never presented as forward guidance.

_BLOCKING_GUIDANCE_REFUSALS = frozenset(_OPERATING_DRIVER_DATA["blocking_guidance_refusals"])
_TREND_REVENUE_LEVEL_KINDS = ("revenue", "streaming_revenue", "subscription_revenue", "service_revenue", "arr", "rpo", "backlog")


def _annual_period_key(driver: dict) -> tuple[int, str] | None:
    period_end = str(driver.get("period_end") or "")
    if len(period_end) < 10 or not period_end[:4].isdigit():
        return None
    return int(period_end[:4]), period_end[5:10]


def _trend_series(drivers: dict, kinds: tuple[str, ...]) -> list[dict]:
    """Validated same-definition annual series for ``kinds`` (one entry per definition group)."""
    coverage = drivers.get("coverage") or {}
    multi_segment = bool(coverage.get("multi_segment"))
    grouped: dict[tuple, list[dict]] = {}
    for driver in drivers.get("drivers") or []:
        if not isinstance(driver, dict) or driver.get("kind") not in kinds or driver.get("status") != "validated" or driver.get("value") is None:
            continue
        if driver.get("period_type") not in {None, "annual"}:
            continue
        key = (
            driver["kind"],
            driver.get("segment"),
            driver.get("unit"),
            driver.get("currency"),
            driver.get("basis"),
            driver.get("period_type"),
            driver.get("currency_basis"),
            driver.get("accounting_basis"),
        )
        grouped.setdefault(key, []).append(driver)
    series: list[dict] = []
    for key in sorted(grouped, key=lambda item: tuple(str(part or "") for part in item)):
        rows = grouped[key]
        segment = key[1]
        if multi_segment and segment is not None:
            continue
        by_period: dict[tuple[int, str], dict] = {}
        duplicate_period = False
        for driver in rows:
            period_key = _annual_period_key(driver)
            if period_key is None:
                continue
            if period_key in by_period:
                duplicate_period = True
            by_period[period_key] = driver
        if duplicate_period or len(by_period) < 2:
            continue
        ordered = [by_period[period_key] for period_key in sorted(by_period)]
        series.append(
            {
                "kind": key[0],
                "segment": segment,
                "unit": key[2],
                "currency": key[3],
                "basis": key[4],
                "period_type": key[5],
                "currency_basis": key[6],
                "accounting_basis": key[7],
                "drivers": ordered,
                "periods": [str(driver.get("period_end")) for driver in ordered],
                "values": [float(driver["value"]) for driver in ordered],
                "evidence_ids": sorted({eid for driver in ordered for eid in driver.get("evidence_ids") or []}),
                "driver_ids": [str(driver.get("driver_id")) for driver in ordered],
            }
        )
    return series


def _consecutive_growths(series: dict) -> list[float]:
    growths: list[float] = []
    rows = series["drivers"]
    for previous, current in itertools.pairwise(rows):
        prev_key, curr_key = _annual_period_key(previous), _annual_period_key(current)
        if prev_key is None or curr_key is None:
            continue
        if curr_key[0] - prev_key[0] != 1 or curr_key[1] != prev_key[1]:
            continue
        prev_value, curr_value = float(previous["value"]), float(current["value"])
        if prev_value <= 0 or not math.isfinite(prev_value) or not math.isfinite(curr_value):
            continue
        growths.append(curr_value / prev_value - 1.0)
    return growths


def _damped_growth_path(observed: list[float], horizon: int) -> list[float]:
    anchor = median(observed)
    if anchor is None:  # callers guarantee a non-empty finite series
        raise ValueError("median anchor requires at least one observation")
    latest = float(observed[-1])
    low_bound = max(-0.5, min(observed) - 0.05)
    high_bound = min(0.6, max(observed) + 0.05)
    path: list[float] = []
    for offset in range(horizon):
        value = anchor + (latest - anchor) * (0.5 ** (offset + 1))
        value = min(max(value, low_bound), high_bound)
        if len(observed) == 1:
            value *= 0.75
            value = min(max(value, -0.5), 0.6)
        path.append(round(float(value), 10))
    return path


def _damped_margin_path(observed: list[float], horizon: int) -> list[float]:
    anchor = median(observed)
    if anchor is None:  # callers guarantee a non-empty finite series
        raise ValueError("median anchor requires at least one observation")
    latest = float(observed[-1])
    low_bound = max(-1.0, min(observed) - 0.02)
    high_bound = min(1.0, max(observed) + 0.02)
    path: list[float] = []
    for offset in range(horizon):
        value = anchor + (latest - anchor) * (0.5 ** (offset + 1))
        path.append(round(min(max(float(value), low_bound), high_bound), 10))
    return path


def _trend_candidate_result(
    *,
    rates: list[float],
    observed: list[float],
    series: dict,
    label: str,
    limitations: list[str],
    base_revenue: float,
    base_year: int,
    base_currency: str | None,
    horizon: int,
    start_year: int,
) -> dict:
    anchor_median = median(observed)
    source = f"validated {label} driver trend ({series.get('kind')}); driver_ids={series.get('driver_ids')}"
    basis_rows = [{"year": start_year + offset, "growth": rates[offset], "growth_kind": "driver_trend", "source": source} for offset in range(horizon)]
    return _growth_result(
        rates=rates,
        basis_rows=basis_rows,
        basis_kind="driver_trend",
        confidence="low",
        source=source,
        evidence_ids=series.get("evidence_ids") or [],
        limitations=limitations,
        base_revenue=base_revenue,
        base_year=base_year,
        currency=base_currency,
        provenance={
            "growth_kind": label,
            "kind": series.get("kind"),
            "segment": series.get("segment"),
            "periods": series.get("periods"),
            "observed_growths": [round(float(value), 10) for value in observed],
            "observed_values": [float(value) for value in series.get("values") or []],
            "anchor_median": round(anchor_median, 10) if anchor_median is not None else None,
            "definition": {
                "unit": series.get("unit"),
                "currency": series.get("currency"),
                "basis": series.get("basis"),
                "period_type": series.get("period_type"),
                "currency_basis": series.get("currency_basis"),
                "accounting_basis": series.get("accounting_basis"),
            },
            "method": "damped trend: median anchor, latest deviation halved yearly, clamped to observed range (+5pp growth); single growth observation haircut 25%",
        },
    )


def _trend_forecast(drivers: dict, history: list[dict], horizon: int, limitations: list[str]) -> tuple[dict | None, dict | None, list[str]]:
    limitations = list(limitations)
    base = _growth_base(drivers, history)
    if base is None:
        return None, _refusal("base_revenue_unavailable", "a driver-trend forecast requires historical revenue or a validated revenue driver to anchor the path", stage="forecast"), limitations
    base_revenue, base_year, base_currency = base
    start_year = base_year + 1
    searched: list[str] = []

    # A) Paired level factors (both present): product growth per annual transition.
    for volume_kind, price_kind in _PAIR_DEFINITIONS:
        volume_series = _trend_series(drivers, (volume_kind,))
        price_series = _trend_series(drivers, (price_kind,))
        for volume in volume_series:
            for price in price_series:
                if volume.get("segment") != price.get("segment"):
                    continue
                volume_by_period = {str(driver.get("period_end")): float(driver["value"]) for driver in volume["drivers"]}
                price_by_period = {str(driver.get("period_end")): float(driver["value"]) for driver in price["drivers"]}
                common_periods = sorted(set(volume_by_period) & set(price_by_period))
                if len(common_periods) < 2:
                    continue
                growths: list[float] = []
                valid = True
                for prev_period, curr_period in itertools.pairwise(common_periods):
                    if int(curr_period[:4]) - int(prev_period[:4]) != 1 or curr_period[5:10] != prev_period[5:10]:
                        continue
                    prev_product = volume_by_period[prev_period] * price_by_period[prev_period]
                    curr_product = volume_by_period[curr_period] * price_by_period[curr_period]
                    if prev_product <= 0 or not math.isfinite(prev_product) or not math.isfinite(curr_product):
                        valid = False
                        break
                    growths.append(curr_product / prev_product - 1.0)
                if not valid or not growths:
                    continue
                searched.append(f"{volume_kind}x{price_kind} product growth ({len(growths)} annual transition(s))")
                local_limitations = list(limitations)
                local_limitations.append(
                    f"revenue growth is derived from a damped historical trend of validated {volume_kind} x {price_kind} product levels over {common_periods[0]}..{common_periods[-1]} (same segment/definition, >=2 comparable periods); this is a low-confidence trend, not forward guidance, and historical trends are not undampedly extrapolated"
                )
                merged_series = {
                    "kind": f"{volume_kind}x{price_kind}",
                    "segment": volume.get("segment"),
                    "unit": f"{volume.get('unit')}x{price.get('unit')}",
                    "currency": price.get("currency"),
                    "basis": f"{volume.get('basis')}/{price.get('basis')}",
                    "period_type": volume.get("period_type"),
                    "currency_basis": volume.get("currency_basis"),
                    "accounting_basis": volume.get("accounting_basis"),
                    "drivers": volume["drivers"],
                    "periods": common_periods,
                    "values": [volume_by_period[period] * price_by_period[period] for period in common_periods],
                    "evidence_ids": sorted(set(volume.get("evidence_ids") or []) | set(price.get("evidence_ids") or [])),
                    "driver_ids": [*(volume.get("driver_ids") or []), *(price.get("driver_ids") or [])],
                }
                rates = _damped_growth_path(growths, horizon)
                return (
                    _trend_candidate_result(
                        rates=rates,
                        observed=growths,
                        series=merged_series,
                        label=f"{volume_kind}x{price_kind}",
                        limitations=local_limitations,
                        base_revenue=base_revenue,
                        base_year=base_year,
                        base_currency=base_currency or price.get("currency"),
                        horizon=horizon,
                        start_year=start_year,
                    ),
                    None,
                    local_limitations,
                )

    # B) Direct revenue_growth observations (>= 2, same definition/segment-eligible).
    growth_series = _trend_series(drivers, ("revenue_growth",))
    eligible_growth = [series for series in growth_series if len(series["values"]) >= 2]
    if len(eligible_growth) == 1:
        series = eligible_growth[0]
        observed = [float(value) for value in series["values"]]
        searched.append(f"revenue_growth observations {series['periods']}")
        local_limitations = list(limitations)
        local_limitations.append(
            f"revenue growth is derived from a damped trend of validated revenue_growth drivers over {series['periods']} (same definition, >=2 comparable periods); low confidence, not forward guidance"
        )
        return (
            _trend_candidate_result(
                rates=_damped_growth_path(observed, horizon),
                observed=observed,
                series=series,
                label="revenue_growth",
                limitations=local_limitations,
                base_revenue=base_revenue,
                base_year=base_year,
                base_currency=base_currency,
                horizon=horizon,
                start_year=start_year,
            ),
            None,
            local_limitations,
        )
    if len(eligible_growth) > 1:
        searched.append("revenue_growth trend refused as ambiguous (multiple eligible definitions/segments)")

    # B2) volume_growth x price_growth observations on common periods.
    volume_growth_series = _trend_series(drivers, ("volume_growth",))
    price_growth_series = _trend_series(drivers, ("price_growth",))
    for volume in volume_growth_series:
        for price in price_growth_series:
            if volume.get("segment") != price.get("segment"):
                continue
            price_by_period = {str(driver.get("period_end")): float(driver["value"]) for driver in price["drivers"]}
            observed: list[float] = []
            periods: list[str] = []
            for driver in volume["drivers"]:
                period_end = str(driver.get("period_end"))
                if period_end in price_by_period:
                    observed.append((1.0 + float(driver["value"])) * (1.0 + price_by_period[period_end]) - 1.0)
                    periods.append(period_end)
            if len(observed) >= 2:
                searched.append(f"volume_growth x price_growth on {periods}")
                merged = {**volume, "kind": "volume_growthxprice_growth", "periods": periods, "values": [float(driver["value"]) for driver in volume["drivers"]]}
                local_limitations = list(limitations)
                local_limitations.append(
                    "revenue growth combines validated volume_growth and price_growth trends on common periods ((1+volume)x(1+price)-1), damped; low confidence, not forward guidance"
                )
                return (
                    _trend_candidate_result(
                        rates=_damped_growth_path(observed, horizon),
                        observed=observed,
                        series=merged,
                        label="volume_growthxprice_growth",
                        limitations=local_limitations,
                        base_revenue=base_revenue,
                        base_year=base_year,
                        base_currency=base_currency,
                        horizon=horizon,
                        start_year=start_year,
                    ),
                    None,
                    local_limitations,
                )

    # C) FX-neutral growth trend (reported proxy, explicitly limited) / reported+FX combined.
    neutral_series = _trend_series(drivers, ("fx_neutral_growth",))
    fx_series = _trend_series(drivers, ("fx",))
    eligible_neutral = [series for series in neutral_series if len(series["values"]) >= 2]
    if len(eligible_neutral) == 1:
        series = eligible_neutral[0]
        fx_by_period = {}
        if len(fx_series) == 1:
            fx_by_period = {str(driver.get("period_end")): float(driver["value"]) for driver in fx_series[0]["drivers"]}
        observed = []
        for driver in series["drivers"]:
            period_end = str(driver.get("period_end"))
            fx_value = fx_by_period.get(period_end)
            observed.append((1.0 + float(driver["value"])) * (1.0 + fx_value) - 1.0 if fx_value is not None else float(driver["value"]))
        searched.append(f"fx_neutral_growth observations {series['periods']}")
        local_limitations = list(limitations)
        if fx_by_period:
            local_limitations.append("revenue growth combines validated fx_neutral_growth and fx driver trends on common periods, damped; low confidence, not forward guidance")
        else:
            local_limitations.append(
                "revenue growth is derived from a damped validated fx_neutral_growth trend used as a reported-growth proxy because no validated fx trend on the same periods is available; FX effects may differ"
            )
        return (
            _trend_candidate_result(
                rates=_damped_growth_path(observed, horizon),
                observed=observed,
                series=series,
                label="fx_neutral_growth",
                limitations=local_limitations,
                base_revenue=base_revenue,
                base_year=base_year,
                base_currency=base_currency,
                horizon=horizon,
                start_year=start_year,
            ),
            None,
            local_limitations,
        )

    # D) Revenue-like level trend (revenue / segment revenue / ARR / RPO / backlog levels).
    for kind in _TREND_REVENUE_LEVEL_KINDS:
        level_series = _trend_series(drivers, (kind,))
        eligible = []
        for series in level_series:
            growths = _consecutive_growths(series)
            if growths:
                eligible.append((series, growths))
        if len(eligible) == 1:
            series, growths = eligible[0]
            searched.append(f"{kind} level growths {series['periods']}")
            local_limitations = list(limitations)
            local_limitations.append(
                f"revenue growth is derived from a damped trend of validated {kind} levels over {series['periods']} (>=2 comparable annual periods, same definition; {len(growths)} annual growth observation(s)); low confidence, not forward guidance"
                + ("; ARR/RPO/backlog levels are revenue indicators, so recognized revenue growth may differ" if kind in {"arr", "rpo", "backlog"} else "")
            )
            return (
                _trend_candidate_result(
                    rates=_damped_growth_path(growths, horizon),
                    observed=growths,
                    series=series,
                    label=f"{kind}_levels",
                    limitations=local_limitations,
                    base_revenue=base_revenue,
                    base_year=base_year,
                    base_currency=base_currency or series.get("currency"),
                    horizon=horizon,
                    start_year=start_year,
                ),
                None,
                local_limitations,
            )
        if len(eligible) > 1:
            searched.append(f"{kind} level trend refused as ambiguous (multiple eligible definitions/segments)")

    limitations.append(
        "no driver-trend path is available: a trend requires >=2 comparable annual periods of validated drivers sharing one exact definition (kind/segment/unit/currency/basis/period_type/currency_basis/accounting_basis); searched "
        + (", ".join(searched) if searched else "paired volumexprice levels, revenue_growth, volume/price growth, fx_neutral_growth and revenue-like levels")
    )
    return (
        None,
        _refusal(
            "insufficient_driver_trend_evidence",
            "insufficient or contradictory validated driver history for a damped trend path (>=2 comparable annual periods, same definition, validated status required); historical values are not extrapolated and forward values are not fabricated",
            stage="forecast",
            kind="driver_trend",
            factor="trend",
        ),
        limitations,
    )


def _resolve_margin_path(drivers: dict, history: list[dict], horizon: int, forward_guidance, base_year: int | None, limitations: list[str]) -> tuple[dict | None, dict | None, list[str]]:
    limitations = list(limitations)
    if base_year is None:
        base = _growth_base(drivers, history)
        if base is not None:
            base_year = base[1]
    if base_year is None:
        margin_periods = [
            str(driver.get("period_end") or "")[:4]
            for driver in drivers.get("drivers") or []
            if isinstance(driver, dict) and driver.get("kind") == "operating_margin" and str(driver.get("period_end") or "")[:4].isdigit()
        ]
        if margin_periods:
            base_year = max(int(year) for year in margin_periods)
    if base_year is None:
        structured_entries, _lim = _structured_normalized_entries(forward_guidance)
        period_years = [int(entry["period_year"]) for entry in structured_entries if entry.get("kind") == "operating_margin" and entry.get("period_year") is not None]
        if period_years:
            base_year = min(period_years) - 1
    if base_year is None:
        return (
            None,
            _refusal(
                "base_revenue_unavailable",
                "an operating-margin path requires a forecast base year from history or a validated operating_margin driver",
                stage="forecast",
                kind="operating_margin",
                factor="margin",
            ),
            limitations,
        )
    start_year = int(base_year) + 1

    guidance, guidance_refusal = _resolve_growth_component(forward_guidance, "operating_margin", horizon, start_year)
    if guidance is not None:
        values = [float(value) for value in guidance["values"]]
        for value in values:
            if not math.isfinite(value) or value < -1.0 or value > 1.0:
                return (
                    None,
                    _refusal("forward_margin_invalid", "forward operating margin must be finite and within [-100%, 100%]", stage="forecast", kind="operating_margin", factor="margin"),
                    limitations,
                )
        basis_kind = "structured_guidance" if guidance.get("origin") == "structured" else "guidance"
        local_limitations = list(limitations)
        local_limitations.append(
            "operating (EBIT) margin is sourced from validated forward operating-margin guidance mapped to the ebit_margin assumption; gross-margin guidance alone is never substituted for EBIT margin"
        )
        if guidance.get("single_period"):
            local_limitations.append("single-period margin guidance is broadcast across the forecast horizon; no later-year margin guidance was supplied")
        return (
            {
                "values": [round(value, 10) for value in values],
                "basis_kind": basis_kind,
                "confidence": "medium" if basis_kind == "structured_guidance" else "high",
                "source": guidance["source"],
                "evidence_ids": list(guidance["evidence_ids"]),
                "base_year": int(base_year),
                "provenance": {"kind": "operating_margin_guidance", "origin": guidance.get("origin"), "guidance_metric": guidance.get("guidance_metric")},
            },
            None,
            local_limitations,
        )
    if guidance_refusal is not None:
        return None, guidance_refusal, limitations

    margin_series = _trend_series(drivers, ("operating_margin",))
    eligible = [series for series in margin_series if len(series["values"]) >= 2]
    if len(eligible) == 1:
        series = eligible[0]
        observed = [float(value) for value in series["values"]]
        values = _damped_margin_path(observed, horizon)
        source = f"validated operating_margin driver trend; driver_ids={series.get('driver_ids')}"
        local_limitations = list(limitations)
        local_limitations.append(
            f"operating (EBIT) margin is derived from a damped trend of validated operating_margin drivers over {series['periods']} (same definition, >=2 comparable periods); low confidence, not forward guidance"
        )
        anchor_median = median(observed)
        return (
            {
                "values": values,
                "basis_kind": "driver_trend",
                "confidence": "low",
                "source": source,
                "evidence_ids": list(series.get("evidence_ids") or []),
                "base_year": int(base_year),
                "provenance": {
                    "kind": "operating_margin_trend",
                    "periods": series.get("periods"),
                    "observed_margins": [round(value, 10) for value in observed],
                    "anchor_median": round(anchor_median, 10) if anchor_median is not None else None,
                    "definition": {
                        "unit": series.get("unit"),
                        "currency": series.get("currency"),
                        "basis": series.get("basis"),
                        "period_type": series.get("period_type"),
                        "currency_basis": series.get("currency_basis"),
                        "accounting_basis": series.get("accounting_basis"),
                    },
                    "method": "damped trend: median anchor, latest deviation halved yearly, clamped to observed range (+2pp)",
                },
            },
            None,
            local_limitations,
        )
    if len(eligible) > 1:
        return (
            None,
            _refusal(
                "ambiguous_driver_trend",
                "multiple eligible operating_margin trend definitions/segments exist; a single margin trend cannot be selected without mixing definitions",
                stage="forecast",
                kind="operating_margin",
                factor="margin",
            ),
            limitations,
        )
    return (
        None,
        _refusal(
            "insufficient_driver_trend_evidence",
            "no validated forward operating-margin guidance and fewer than 2 comparable validated operating_margin periods (same definition) are available; margin is not extrapolated",
            stage="forecast",
            kind="operating_margin",
            factor="margin",
        ),
        limitations,
    )


def _attach_margin_path(forecast: dict, drivers: dict, history: list[dict], horizon: int, forward_guidance, limitations: list[str]) -> dict:
    forecast = dict(forecast)
    forecast.setdefault("operating_margin", [])
    forecast.setdefault("ebit_margin", [])
    forecast.setdefault("margin_basis", [])
    forecast.setdefault("margin_basis_kind", None)
    forecast.setdefault("margin_source_kind", None)
    forecast.setdefault("margin_confidence", None)
    forecast.setdefault("source_kind", forecast.get("revenue_source_kind") or forecast.get("basis_kind"))
    forecast.setdefault("revenue_source_kind", forecast.get("basis_kind") if forecast.get("revenue_growth") else None)
    forecast.setdefault("confidence", "high" if forecast.get("basis_kind") == "two_factor" else None)
    provenance = forecast.get("provenance") if isinstance(forecast.get("provenance"), dict) else {}
    if "revenue" not in provenance:
        provenance = {
            **provenance,
            "revenue": {
                "basis_kind": forecast.get("basis_kind"),
                "confidence": forecast.get("confidence"),
                "source": "; ".join(str(item.get("source")) for item in forecast.get("basis") or [] if isinstance(item, dict) and item.get("source")) or None,
                "evidence_ids": list(forecast.get("evidence_ids") or []),
                "pair_ids": list(forecast.get("pair_ids") or []),
            },
        }
    forecast["provenance"] = {**provenance, "margin": provenance.get("margin")}
    base_year = forecast.get("base_year")
    margin, margin_refusal, margin_limitations = _resolve_margin_path(
        drivers, history, horizon, forward_guidance, int(base_year) if isinstance(base_year, int) else None, list(forecast.get("limitations") or limitations)
    )
    forecast["limitations"] = dedupe(margin_limitations)
    if margin is None:
        if margin_refusal is not None:
            forecast["limitations"] = dedupe([*forecast["limitations"], f"operating-margin path unavailable: {margin_refusal.get('detail')}"])
        forecast["provenance"] = {**forecast["provenance"], "margin": None}
        return forecast
    values = [float(value) for value in margin["values"]]
    start_year = int(margin["base_year"]) + 1
    forecast["operating_margin"] = values
    forecast["ebit_margin"] = list(values)
    forecast["margin_basis"] = [{"year": start_year + offset, "margin": values[offset], "source": margin["source"]} for offset in range(len(values))]
    forecast["margin_basis_kind"] = margin["basis_kind"]
    forecast["margin_source_kind"] = margin["basis_kind"]
    forecast["margin_confidence"] = margin["confidence"]
    if not forecast.get("revenue_growth"):
        forecast["basis_kind"] = margin["basis_kind"]
        forecast["source_kind"] = margin["basis_kind"]
        forecast["confidence"] = margin["confidence"]
    forecast["evidence_ids"] = sorted(set(forecast.get("evidence_ids") or []) | set(margin.get("evidence_ids") or []))
    forecast["provenance"] = {
        **forecast["provenance"],
        "margin": {
            **(margin.get("provenance") or {}),
            "basis_kind": margin["basis_kind"],
            "confidence": margin["confidence"],
            "source": margin["source"],
            "evidence_ids": list(margin.get("evidence_ids") or []),
        },
    }
    return forecast


def _margin_only_forecast(drivers: dict, history: list[dict], horizon: int, forward_guidance, limitations: list[str]) -> dict | None:
    margin, _refusal_item, margin_limitations = _resolve_margin_path(drivers, history, horizon, forward_guidance, None, limitations)
    if margin is None:
        return None
    base = _growth_base(drivers, history)
    base_revenue = base[0] if base else None
    base_year = int(margin["base_year"])
    base_currency = base[2] if base else None
    forecast = _growth_result(
        rates=[],
        basis_rows=[],
        basis_kind=margin["basis_kind"],
        confidence=margin["confidence"],
        source=margin["source"],
        evidence_ids=margin.get("evidence_ids") or [],
        limitations=margin_limitations,
        base_revenue=float(base_revenue) if base_revenue is not None else 0.0,
        base_year=base_year,
        currency=base_currency,
        provenance={"kind": "margin_only"},
    )
    forecast["base_revenue"] = round(float(base_revenue), 6) if base_revenue is not None else None
    forecast["revenue_source_kind"] = None
    forecast["source_kind"] = margin["basis_kind"]
    attached = _attach_margin_path(forecast, drivers, history, horizon, forward_guidance, margin_limitations)
    attached["available"] = True
    attached["revenue_growth"] = []
    attached["basis"] = []
    return attached


def _growth_base(drivers: dict, history: list[dict]) -> tuple[float, int, str | None] | None:
    latest = _latest_history_revenue(history)
    if latest is not None and latest[1] > 0:
        currency = None
        for row in history or []:
            if not isinstance(row, dict):
                continue
            period = _period_from_value(row.get("period_end") or row.get("period") or row.get("as_of"))
            metrics = row.get("metrics") if isinstance(row.get("metrics"), dict) else {}
            revenue = _num(row.get("revenue"))
            if revenue is None:
                revenue = _num(metrics.get("revenue"))
            if period == latest[0] and revenue is not None and revenue > 0:
                currency = _normalise_currency(row.get("currency") or metrics.get("currency"))
        if currency is None:
            coverage = drivers.get("coverage") or {}
            segment_currencies = {str(row.get("currency")) for row in coverage.get("segments") or [] if isinstance(row, dict) and row.get("currency")}
            if len(segment_currencies) == 1:
                currency = next(iter(segment_currencies))
        return latest[1], latest[0].year, currency
    candidates: list[tuple[date, float, str | None, bool]] = []
    for driver in drivers.get("drivers") or []:
        if not isinstance(driver, dict) or driver.get("kind") != "revenue" or driver.get("status") != "validated" or driver.get("value") is None:
            continue
        period_end = str(driver.get("period_end") or "")
        if not period_end[:4].isdigit():
            continue
        value = _normalized_absolute(driver)
        if value is None or value <= 0:
            continue
        period = date.fromisoformat(period_end[:10]) if len(period_end) >= 10 else date(int(period_end[:4]), 12, 31)
        candidates.append((period, value, driver.get("currency"), driver.get("period_type") == "annual"))
    if not candidates:
        return None
    annual = [row for row in candidates if row[3]]
    selected = max(annual or candidates, key=lambda row: row[0])
    return selected[1], selected[0].year, selected[2]


def _normalized_absolute(driver: dict) -> float | None:
    normalized = _num(driver.get("normalized_value"))
    if normalized is not None and driver.get("normalized_unit") == _NORMALIZATION_SCALE_UNIT:
        return normalized * 1_000_000.0
    return _num(driver.get("value"))


def _resolve_growth_component(forward_guidance, kind: str, horizon: int, start_year: int) -> tuple[dict | None, dict | None]:
    entries = _forward_entries(forward_guidance, kind, None, 1)
    if not entries:
        return None, None
    original_period = entries[0].get("period") if entries else None
    aligned = []
    for candidate in entries:
        period_year = candidate.get("period_year")
        if period_year is None or candidate.get("values") or candidate.get("year_values"):
            aligned.append(candidate)
            continue
        try:
            if int(period_year) == int(start_year):
                aligned.append(candidate)
        except (TypeError, ValueError):
            aligned.append(candidate)
    entries = aligned or [entry for entry in entries if entry.get("period_year") is None or entry.get("values") or entry.get("year_values") or str(entry.get("period_year")) >= str(start_year)]
    if not entries:
        # Only stale prior-year growth guidance exists. Record the misalignment as a refusal so a
        # totally unsupported forecast is not silently downgraded; level/segment/KPI fallbacks can
        # still supply a valid current-year path (the refusal is then superseded by the result).
        return None, _refusal(
            "guidance_period_misaligned",
            f"forward {kind} growth guidance period {original_period} does not align with forecast year {start_year}",
            stage="forecast",
            kind=kind,
            factor="growth",
        )
    if len(entries) > 1:
        distinct = {(tuple(entry.get("values") or []), entry.get("value"), entry.get("period_year"), entry.get("source")) for entry in entries}
        if len(distinct) == 1:
            entries = entries[:1]
        else:
            return None, _refusal("ambiguous_forward_path", f"multiple forward {kind} growth paths match the consolidated forecast", stage="forecast", kind=kind, factor="growth")
    entry = entries[0]
    status = str(entry.get("status") or "").strip().lower()
    source = str(entry.get("source") or "").strip()
    if status != "validated" or not source:
        invalid_reason = str(entry.get("_invalid_reason") or "forward_path_not_validated")
        return None, _refusal(
            invalid_reason,
            f"forward {kind} growth basis must carry status='validated' and a non-empty source (got status={status or 'missing'!r}; structured-guidance reason={invalid_reason})",
            stage="forecast",
            kind=kind,
            factor="growth",
        )
    period_refusal = _entry_period_year_refusal(entry, start_year, kind=kind, factor="growth")
    if period_refusal is not None:
        return None, period_refusal
    try:
        values, problem = _growth_values(entry, horizon, start_year)
    except (TypeError, ValueError):
        values, problem = None, "forward_path_invalid"
    if values is None:
        return None, _refusal(problem or "forward_path_invalid", f"forward {kind} growth basis could not be resolved", stage="forecast", kind=kind, factor="growth")
    for value in values:
        if not math.isfinite(value) or value <= -1.0:
            return None, _refusal("forward_growth_rate_invalid", f"forward {kind} growth rate must be finite and greater than -100%", stage="forecast", kind=kind, factor="growth")
    return {
        "kind": kind,
        "values": values,
        "source": source,
        "evidence_ids": sorted({str(eid) for eid in entry.get("evidence_ids") or [] if str(eid)}),
        "origin": entry.get("_origin") or "legacy",
        "currency": _normalise_currency(entry.get("currency")),
        "period_year": entry.get("period_year"),
        "single_period": bool(entry.get("_single_period")),
        "guidance_metric": entry.get("_guidance_metric") or kind,
    }, None


def _growth_values(entry: dict, horizon: int, start_year: int) -> tuple[list[float] | None, str | None]:
    return _series_from_entry(entry, horizon, start_year)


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
        "basis_kind": None,
        "refusals": refusals,
        "limitations": dedupe(limitations),
        "pair_id": None,
        "pair_ids": [],
        "segment": None,
        "segments": None,
        "base_revenue": None,
        "base_year": None,
        "currency": None,
        "evidence_ids": [],
        "operating_margin": [],
        "ebit_margin": [],
        "margin_basis": [],
        "margin_basis_kind": None,
        "margin_source_kind": None,
        "margin_confidence": None,
        "source_kind": None,
        "revenue_source_kind": None,
        "confidence": None,
        "provenance": {"revenue": None, "margin": None},
    }


def _refusal(reason: str, detail: str | None = None, *, stage: str | None = None, **extra) -> dict:
    payload = {"stage": stage or ("reconciliation" if extra.get("pair_id") else "extraction"), "reason": reason, "detail": detail}
    payload.update({key: value for key, value in extra.items() if value is not None})
    return payload


def _sorted_refusals(refusals: list[dict]) -> list[dict]:
    return sorted(refusals, key=lambda item: (str(item.get("stage") or ""), str(item.get("reason") or ""), str(item.get("pair_id") or item.get("driver_id") or "")))


def _format_fraction(value) -> str:
    return "n/a" if value is None else f"{float(value):.1%}"


def _format_value(value) -> str:
    return "n/a" if value is None else f"{float(value):.10g}"


__all__ = [
    "DRIVER_KINDS",
    "OperatingDriver",
    "apply_driver_forecast",
    "build_business_driver_assessment",
    "extract_operating_drivers",
    "merge_extracted_driver_facts",
    "propose_driver_forecast",
]
