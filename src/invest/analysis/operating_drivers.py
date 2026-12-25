"""Milestone 7.2G-R9 — business-specific operating drivers and two-factor forecasts.

This module extracts deterministic operating drivers from evidence text: revenue and
segment-revenue levels, revenue/volume/price growth, FX-neutral growth and the implied FX
effect, operating margin and margin change, subscribers/members, ARPU/ARM, units/volume,
price (including realized price per barrel), occupancy, store/restaurant count,
comparable/same-store sales, ARR, RPO, production/reserves, NIM and loan growth. It
validates them and, when a complete reconciled two-factor path exists, derives a
revenue-growth path from forward volume and price. It is pure and offline: no AI, network
access or hidden assumptions.

Design rules
------------
* A two-factor path (``subscribers x ARPU``, ``members x ARM``, ``units x price`` or
  ``volume x price``) is quantitative only when both factors are individually validated,
  unit/currency consistent, belong to the same segment and period, and their product
  reconciles to reported segment revenue within :data:`RECONCILIATION_TOLERANCE` (5%).
  Otherwise the pair is refused.
* Non-pair drivers (revenue level, growth, FX-neutral growth, margins, ARR/RPO, NIM, ...)
  are captured even when no volume/price pair exists. A numeric value is ``validated``
  only when it has a parseable period and unit; a value lacking an explicit period (or a
  count basis) is ``partial``/``qualitative``; a value that cannot be trusted is
  ``refused``. One-sided bounds carry ``low``/``high`` and are only ``partial``.
* Missing values never become zero: absent data is represented by ``None`` with a
  ``refused``/``qualitative`` status and an explicit refusal/limitation. When no numeric
  driver is found the refusal/limitation list names the vocabulary that was searched.
* Historical drivers alone never justify a forward volume/price path. The two-factor
  forecast is available only when a validated forward path is supplied for **both**
  factors. A growth-based path is allowed only when forward guidance supplies a
  validated growth basis (``revenue_growth``, or ``fx_neutral_growth`` plus a validated
  ``fx`` effect); forward volume/price values are never fabricated.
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
* Absolute monetary levels (plain revenue/income line items) are ``financial_observation``
  records, not operating KPIs. Only operating KPIs (subscribers, ARPU, units, volume,
  price, occupancy, ARR, RPO, NIM, growth rates, margins, ...) count towards
  ``driver_count``; the ``counts`` block reports both categories explicitly.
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

from .evidence_scope import subject_evidence

RECONCILIATION_TOLERANCE = 0.05
CONTRADICTION_TOLERANCE = 0.01

_MONETARY_SCALES = (1.0, 1e3, 1e6, 1e9)
_MONETARY_SCALE_LABELS = {1.0: "absolute", 1e3: "thousand", 1e6: "million", 1e9: "billion"}
_SCALE_FACTORS = {
    "thousand": 1e3,
    "k": 1e3,
    "million": 1e6,
    "mn": 1e6,
    "m": 1e6,
    "billion": 1e9,
    "bn": 1e9,
    "b": 1e9,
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
    "members": "members",
    "arpu": "currency/subscriber",
    "arm": "currency/member",
    "units": "units",
    "volume": "volume",
    "price": "currency/unit",
    "occupancy": "fraction",
    "stores": "stores",
    "restaurants": "restaurants",
    "take_rate": "fraction",
    "backlog": "currency",
    "revenue": "currency",
    "revenue_growth": "fraction",
    "volume_growth": "fraction",
    "price_growth": "fraction",
    "fx_neutral_growth": "fraction",
    "fx": "fraction",
    "operating_margin": "fraction",
    "margin_change": "fraction",
    "same_store_sales": "fraction",
    "arr": "currency",
    "rpo": "currency",
    "reserves": "volume",
    "nim": "fraction",
    "loan_growth": "fraction",
}
_STOCK_COUNT_KINDS = frozenset({"subscribers", "members", "stores", "restaurants"})
_MONETARY_KINDS = frozenset({"arpu", "arm", "price", "backlog", "revenue", "arr", "rpo"})
# Absolute monetary levels are subject to table scale conventions (thousands/millions);
# per-unit monetary rates are already dimensioned in currency per subscriber/unit/barrel.
_LEVEL_MONETARY_KINDS = frozenset({"revenue", "backlog", "arr", "rpo"})
_FINANCIAL_OBSERVATION_KINDS = frozenset({"revenue"})
_NORMALIZATION_SCALE_UNIT = "millions"
_NORMALIZATION_LIMITATION = "scale not explicit; normalized to millions assuming unscaled input"
_RATE_KINDS = frozenset(
    {
        "occupancy",
        "take_rate",
        "revenue_growth",
        "volume_growth",
        "price_growth",
        "fx_neutral_growth",
        "fx",
        "operating_margin",
        "same_store_sales",
        "nim",
        "loan_growth",
    }
)
_BPS_KINDS = frozenset({"margin_change"})
_NONNEGATIVE_RATE_KINDS = frozenset({"occupancy", "take_rate", "same_store_sales", "nim"})
_LEGACY_KINDS = frozenset({"subscribers", "units", "stores", "arpu", "price", "occupancy", "take_rate", "backlog"})
_STATUS_RANK = {"validated": 0, "partial": 1, "qualitative": 2, "refused": 3}
_NEGATIVE_DIRECTIONS = frozenset({"declined", "decreased", "contracted", "contraction", "decline", "fell", "down", "was down", "were down"})
_PAIR_DEFINITIONS = (("subscribers", "arpu"), ("members", "arm"), ("units", "price"), ("volume", "price"))
_BASIS_RANK = {"average": 0, "period": 1, "year_over_year": 1, "point_in_time": 2, "annual": 3, "unstated": 9}
_SEGMENT_META_KEYS = frozenset({"consolidated_revenue", "total_revenue", "currency", "reporting_currency", "revenue_unit"})

_I = re.IGNORECASE
_NUMBER = r"(?P<value>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
_SCALE = r"(?:\s*(?P<scale>trillion|billion|million|thousand|bn|mn|k|b|m)\b)?"
_CURRENCY = r"(?P<currency>US\$|[$€£¥]|USD|EUR|GBP|JPY|CNY|CAD|AUD|CHF|INR|KRW|BRL|SEK|NOK|DKK|HKD|SGD)"
_CURRENCY_TOKEN = r"(?:US\$|[$€£¥]|USD|EUR|GBP|JPY|CNY|CAD|AUD|CHF|INR|KRW|BRL|SEK|NOK|DKK|HKD|SGD)"
_SCALE_TOKEN = r"(?P<context_scale>trillions?|billions?|millions?|thousands?|bn|mn)"
_SCALE_CONTEXT_PATTERNS = (
    re.compile(rf"{_CURRENCY_TOKEN}\s*{_SCALE_TOKEN}\b", _I),
    re.compile(rf"\b(?:in|stated\s+in|expressed\s+in|amounts\s+in|of)\s+(?:{_CURRENCY_TOKEN}\s*)?{_SCALE_TOKEN}\b", _I),
)
_RECORD_SCALE_TOKEN = re.compile(r"\b(trillions?|billions?|millions?|thousands?|bn|mn)\b", _I)
_MONTH_DATE = (
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December|"
    r"Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?\s+\d{1,2},?\s+\d{4}"
)
_PERIOD_PATTERNS = (
    re.compile(rf"(?:fiscal\s+)?(?:year|quarter|three\s+months|six\s+months|nine\s+months|period)\s+ended\s+({_MONTH_DATE})", _I),
    re.compile(rf"(?:as\s+of|at)\s+({_MONTH_DATE})", _I),
    re.compile(r"\bQ(?P<quarter>[1-4])\s*(?:(?:FY|CY)\s?)?(?P<quarter_year>20\d{2})\b", _I),
    re.compile(r"\bFY\s?(\d{4})\b", _I),
    re.compile(r"(?:full[-\s]?year|fiscal\s+year|calendar\s+year|year)\s+(\d{4})\b", _I),
    re.compile(r"(?:year|quarter|period)\s+ended\s+(?:\w+\s+\d{1,2},?\s+)?(\d{4})\b", _I),
    re.compile(r"\b(?:fiscal|calendar)\s+(\d{4})\b", _I),
)
_YEAR_ONLY_PATTERN = re.compile(r"\b(?P<year>20\d{2})\b")
_PCT = r"\s*(?:%|percent\b)"
_DIRECTION = r"(?P<direction>grew|increased|rose|were\s+up|was\s+up|gained|up|expanded|improved|declined|decreased|fell|down|contracted)"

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
    re.compile(rf"\b(?:ARPU|average\s+revenue\s+per\s+(?:user|subscriber|customer))\s*(?:of|was|is|at|:|=)?\s*{_CURRENCY}\s*{_NUMBER}{_SCALE}", _I),
    re.compile(rf"\b(?:ARPU|average\s+revenue\s+per\s+(?:user|subscriber|customer))\s*(?:of|was|is|at|:|=)?\s*{_NUMBER}{_SCALE}\s*{_CURRENCY}", _I),
    re.compile(rf"{_CURRENCY}\s*{_NUMBER}{_SCALE}\s*(?:of\s+)?(?:ARPU|average\s+revenue\s+per\s+(?:user|subscriber|customer))\b", _I),
    re.compile(rf"\b(?:ARPU|average\s+revenue\s+per\s+(?:user|subscriber|customer))\s*(?:of|was|is|at|:|=)?\s*{_NUMBER}{_SCALE}", _I),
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
_MEMBER_PATTERNS = (
    re.compile(rf"\b(?:ending\s+|average\s+)?(?:(?:paid|active|total|loyalty)\s+)*members?\s+(?:of|were|was|totaled|reached|stood\s+at)\s+{_NUMBER}{_SCALE}", _I),
    re.compile(rf"\b{_NUMBER}{_SCALE}\s+(?:(?:paid|active|total|loyalty|ending|average)\s+)*members?\b", _I),
    re.compile(rf"\b(?:ending\s+|average\s+)?(?:member\s+count|number\s+of\s+members)\s+(?:of|was|is|totaled|reached)?\s*{_NUMBER}{_SCALE}", _I),
)
_ARM_PATTERNS = (
    re.compile(rf"\b(?:ARM|average\s+revenue\s+per\s+member)\s*(?:of|was|is|at|:|=)?\s*{_CURRENCY}\s*{_NUMBER}{_SCALE}", _I),
    re.compile(rf"\b(?:ARM|average\s+revenue\s+per\s+member)\s*(?:of|was|is|at|:|=)?\s*{_NUMBER}{_SCALE}\s*{_CURRENCY}", _I),
)
_RESTAURANT_PATTERNS = (
    re.compile(rf"\b{_NUMBER}{_SCALE}\s+(?:restaurants?|restaurant\s+locations?)\b", _I),
    re.compile(rf"\b(?:restaurant\s+count|number\s+of\s+restaurants)\s+(?:of|was|is|totaled|reached)?\s*{_NUMBER}{_SCALE}", _I),
)
_VOLUME_PATTERNS = (
    re.compile(rf"\bproduction\s+(?:of|was|were|is|totaled|averaged|reached|stood\s+at)\s+{_NUMBER}{_SCALE}\s*(?:barrels?(?:\s+(?:of\s+oil\s+equivalent|per\s+day))?|boe(?:/(?:d|day))?|bbl)\b", _I),
    re.compile(rf"\b{_NUMBER}{_SCALE}\s*(?:barrels?(?:\s+per\s+day)?|boe(?:/(?:d|day))?|bbl)\s+(?:per\s+day\s+)?(?:of\s+)?(?:production|produced)\b", _I),
    re.compile(rf"\b(?:total\s+|average\s+)?(?:production\s+)?volumes?\s+(?:of|was|were|is|totaled|reached)\s+{_NUMBER}{_SCALE}\s+(?:units?|barrels?|boe)\b", _I),
)
_RESERVES_PATTERNS = (
    re.compile(rf"\b(?:proved\s+|proven\s+)?reserves?\s+(?:of|were|was|totaled|reached|stood\s+at)\s+{_NUMBER}{_SCALE}\s*(?:barrels?|boe|bbl)\b", _I),
    re.compile(rf"\b{_NUMBER}{_SCALE}\s*(?:barrels?|boe|bbl)\s+(?:of\s+)?(?:proved\s+|proven\s+)?reserves?\b", _I),
)
_REVENUE_PATTERNS = (
    re.compile(
        rf"\b(?:total\s+|net\s+|consolidated\s+|segment\s+|quarterly\s+|annual\s+|full[-\s]?year\s+)?revenues?\s+(?:of|was|were|is|totaled|reached|stood\s+at|came\s+in\s+at|:|=)\s*{_CURRENCY}\s*{_NUMBER}{_SCALE}",
        _I,
    ),
    re.compile(
        rf"\b(?:total\s+|net\s+|consolidated\s+|segment\s+|quarterly\s+|annual\s+|full[-\s]?year\s+)?revenues?\s+(?:of|was|were|is|totaled|reached|stood\s+at|came\s+in\s+at|:|=)\s*{_NUMBER}{_SCALE}\s*{_CURRENCY}",
        _I,
    ),
    re.compile(rf"{_CURRENCY}\s*{_NUMBER}{_SCALE}\s+(?:in\s+)?(?:total\s+|net\s+|consolidated\s+|segment\s+)?revenues?\b", _I),
)
_REVENUE_GROWTH_PATTERNS = (
    re.compile(
        rf"\b(?:(?:subscription|service|product|segment|total|net|consolidated|advertising|streaming)\s+)*revenues?\s+{_DIRECTION}\s+(?:by\s+)?\+?{_NUMBER}{_PCT}",
        _I,
    ),
    re.compile(rf"\b(?:year[-\s]over[-\s]year\s+)?(?:revenue\s+)?growth\s+(?:of|was|is|came\s+in\s+at)\s+\+?{_NUMBER}{_PCT}", _I),
    re.compile(rf"\b(?:up|down)\s+\+?{_NUMBER}{_PCT}\s+(?:year[-\s]over[-\s]year|yoy|versus\s+(?:last|prior)\s+year)\b", _I),
    re.compile(rf"\b(?:(?:subscription|service|product|segment|total|net)\s+)*revenues?\s+(?:\+\s*|plus\s+){_NUMBER}{_PCT}", _I),
)
_FX_NEUTRAL_PATTERNS = (
    re.compile(rf"\+?{_NUMBER}{_PCT}\s+(?:of\s+)?(?:growth\s+)?on\s+an?\s+(?:F/X|FX|foreign[-\s]?exchange|constant[-\s]?currency)(?:[-\s]neutral)?\s+basis", _I),
    re.compile(rf"(?:F/X|FX|foreign[-\s]?exchange|constant[-\s]?currency)(?:[-\s]neutral)?\s+(?:revenue\s+)?growth\s+(?:of|was|is|came\s+in\s+at)\s+\+?{_NUMBER}{_PCT}", _I),
    re.compile(rf"(?:grew|increased|rose|up)\s+\+?{_NUMBER}{_PCT}\s+(?:on\s+an?\s+)?(?:F/X|FX|foreign[-\s]?exchange|constant[-\s]?currency)(?:[-\s]neutral)?\b", _I),
)
_OPERATING_MARGIN_PATTERNS = (
    re.compile(rf"\b(?:consolidated\s+|company\s+|adjusted\s+|gaap\s+)?operating\s+margin\s*(?:of|was|were|is|at|came\s+in\s+at|:|=)?\s*{_NUMBER}{_PCT}", _I),
    re.compile(rf"\b{_NUMBER}{_PCT}\s+(?:consolidated\s+|adjusted\s+|gaap\s+)?operating\s+margin\b", _I),
)
_MARGIN_CHANGE_PATTERNS = (
    re.compile(
        rf"\b(?:operating\s+)?margins?\s+(?P<direction>expanded|improved|increased|contracted|declined|decreased)\s+(?:by\s+)?{_NUMBER}\s*(?:basis\s+points?|bps?)\b",
        _I,
    ),
    re.compile(
        rf"\b{_NUMBER}\s*(?:basis\s+points?|bps?)\s+(?:of\s+)?(?:operating\s+)?margin\s+(?P<direction>expansion|improvement|increase|contraction|decline)\b",
        _I,
    ),
)
_SAME_STORE_PATTERNS = (
    re.compile(
        rf"\b(?:comparable|same[-\s]store|comp)\s+(?:store\s+)?sales\s+{_DIRECTION}\s+(?:by\s+)?\+?{_NUMBER}{_PCT}",
        _I,
    ),
    re.compile(rf"\b(?:comparable|same[-\s]store|comp)\s+(?:store\s+)?sales\s+growth\s+(?:of|was)\s+\+?{_NUMBER}{_PCT}", _I),
    re.compile(rf"\b(?:comparable|same[-\s]store)\s+(?:store\s+)?sales\s+(?:\+\s*|plus\s+){_NUMBER}{_PCT}", _I),
)
_ARR_PATTERNS = (
    re.compile(rf"\bARR\s*(?:of|was|were|is|at|reached|totaled|:|=)?\s*{_CURRENCY}\s*{_NUMBER}{_SCALE}", _I),
    re.compile(rf"\b(?:annual\s+recurring\s+revenue|annualized\s+recurring\s+revenue)\s*(?:of|was|were|is|at|reached|totaled|:|=)?\s*{_CURRENCY}\s*{_NUMBER}{_SCALE}", _I),
    re.compile(rf"\bARR\s*(?:of|was|were|is|at|reached|totaled|:|=)?\s*{_NUMBER}{_SCALE}\s*{_CURRENCY}", _I),
)
_RPO_PATTERNS = (
    re.compile(rf"\b(?:RPO|remaining\s+performance\s+obligations?)\s*(?:of|was|were|is|at|reached|totaled|:|=)?\s*{_CURRENCY}\s*{_NUMBER}{_SCALE}", _I),
    re.compile(rf"\b(?:RPO|remaining\s+performance\s+obligations?)\s*(?:of|was|were|is|at|reached|totaled|:|=)?\s*{_NUMBER}{_SCALE}\s*{_CURRENCY}", _I),
)
_NIM_PATTERNS = (
    re.compile(rf"\b(?:net\s+interest\s+margin|NIM)\s*(?:of|was|were|is|at|came\s+in\s+at|:|=)?\s*{_NUMBER}{_PCT}", _I),
    re.compile(rf"\b{_NUMBER}{_PCT}\s+(?:net\s+interest\s+margin|NIM)\b", _I),
)
_LOAN_GROWTH_PATTERNS = (
    re.compile(rf"\bloans?\s+{_DIRECTION}\s+(?:by\s+)?\+?{_NUMBER}{_PCT}", _I),
    re.compile(rf"\bloan\s+growth\s+(?:of|was)\s+\+?{_NUMBER}{_PCT}", _I),
)
_VOLUME_GROWTH_PATTERNS = (
    re.compile(rf"\b(?:unit\s+)?volumes?\s+{_DIRECTION}\s+(?:by\s+)?\+?{_NUMBER}{_PCT}", _I),
    re.compile(rf"\b(?:unit\s+)?volume\s+growth\s+(?:of|was)\s+\+?{_NUMBER}{_PCT}", _I),
)
_PRICE_GROWTH_PATTERNS = (
    re.compile(
        rf"\b(?:average\s+selling\s+price|selling\s+price|price|prices|pricing|price/mix|price\s+and\s+mix)\s+{_DIRECTION}\s+(?:by\s+)?\+?{_NUMBER}{_PCT}",
        _I,
    ),
    re.compile(rf"\b(?:price|pricing|price/mix|price\s+and\s+mix)\s+(?:\+\s*|plus\s+){_NUMBER}{_PCT}", _I),
    re.compile(rf"\b(?:price|pricing|price/mix)\s+growth\s+(?:of|was)\s+\+?{_NUMBER}{_PCT}", _I),
)
_PATTERN_GROUPS = (
    ("subscribers", _SUBSCRIBER_PATTERNS, None),
    ("members", _MEMBER_PATTERNS, None),
    ("units", _UNIT_PATTERNS, None),
    ("volume", _VOLUME_PATTERNS, None),
    ("stores", _STORE_PATTERNS, None),
    ("restaurants", _RESTAURANT_PATTERNS, None),
    ("arpu", _ARPU_PATTERNS, None),
    ("arm", _ARM_PATTERNS, None),
    ("price", _PRICE_PATTERNS, None),
    ("occupancy", _OCCUPANCY_PATTERNS, None),
    ("take_rate", _TAKE_RATE_PATTERNS, None),
    ("backlog", _BACKLOG_PATTERNS, None),
    ("revenue", _REVENUE_PATTERNS, None),
    ("revenue_growth", _REVENUE_GROWTH_PATTERNS, ("revenue", "revenues", "sales", "top line", "top-line")),
    ("fx_neutral_growth", _FX_NEUTRAL_PATTERNS, None),
    ("operating_margin", _OPERATING_MARGIN_PATTERNS, ("operating",)),
    ("margin_change", _MARGIN_CHANGE_PATTERNS, ("operating",)),
    ("same_store_sales", _SAME_STORE_PATTERNS, None),
    ("arr", _ARR_PATTERNS, None),
    ("rpo", _RPO_PATTERNS, None),
    ("reserves", _RESERVES_PATTERNS, None),
    ("nim", _NIM_PATTERNS, None),
    ("loan_growth", _LOAN_GROWTH_PATTERNS, None),
    ("volume_growth", _VOLUME_GROWTH_PATTERNS, None),
    ("price_growth", _PRICE_GROWTH_PATTERNS, None),
)
_SEARCHED_VOCABULARY = "revenue level, revenue/volume/price growth, FX-neutral growth, operating margin and margin change, subscribers/members, ARPU/ARM, units/volume, price/realized price, occupancy, store/restaurant count, comparable/same-store sales, ARR, RPO, production/reserves, NIM and loan growth"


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
    (annual/quarterly/year_to_date/monthly when derivable) and ``currency_basis``
    (``reported``/``constant_currency``). Consumers must use ``normalized_value`` when combining
    monetary drivers from different records.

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
        "limitations": _dedupe(limitations),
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


# --- public forecasting -------------------------------------------------------------------


def propose_driver_forecast(*, drivers: dict, history: list[dict], horizon: int, forward_guidance: dict | None = None) -> dict:
    """Derive a revenue-growth path from sourced forward volume/price or forward growth.

    ``drivers`` is the output of :func:`extract_operating_drivers`. ``history`` is a list of
    historical rows with ``period_end`` and revenue in ``revenue`` or ``metrics.revenue``.

    Two-factor path (preferred): ``forward_guidance`` must supply a **validated** forward path
    for both components of a reconciled pair::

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

    Growth-based path (fallback when no complete two-factor path is available): a **validated**
    forward growth basis may be supplied as ``revenue_growth``, or as ``fx_neutral_growth``
    optionally combined with a separately validated ``fx`` effect::

        {
          "revenue_growth": {"status": "validated", "source": "company outlook", "values": [0.12, 0.10]},
          # or
          "fx_neutral_growth": {"status": "validated", "source": "...", "values": [0.11, 0.09]},
          "fx": {"status": "validated", "source": "...", "values": [0.01, 0.01]},
        }

    Returns::

        {
          "available": bool,
          "revenue_growth": [fraction per year],
          "basis": [{year, volume, price, source, ...}] or [{year, growth, source, ...}],
          "basis_kind": "two_factor" | "growth" | None,
          "refusals": [...],
          "limitations": [...],
          "pair_id"/"pair_ids", "segment"/"segments", "base_revenue", "base_year",
          "currency", "evidence_ids",
        }

    If neither a complete forward two-factor path nor a validated forward growth basis is
    available the function refuses: it never extrapolates historical drivers, fabricates forward
    volume/price values, or inserts zero paths.
    """
    horizon = int(horizon)
    if horizon < 1:
        raise ValueError("horizon must be at least 1")
    drivers = drivers if isinstance(drivers, dict) else {}
    limitations = [str(item) for item in drivers.get("limitations") or [] if item]
    two_factor, refusals, two_factor_limitations = _two_factor_forecast(drivers, history, horizon, forward_guidance, limitations)
    if two_factor is not None:
        return two_factor
    growth, growth_refusal = _growth_forecast(drivers, history, horizon, forward_guidance, two_factor_limitations)
    if growth is not None:
        return growth
    if growth_refusal is not None:
        refusals = [*refusals, growth_refusal]
    return _unavailable_forecast(refusals, two_factor_limitations)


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
            "limitations": _dedupe(limitations),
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
    """Replace the existing ``revenue_growth`` values with a validated driver path, once.

    The input list is deep-copied. The replacement is surgical: only the single
    ``revenue_growth`` assumption row is changed, no row is appended, and the prior values and
    provenance are preserved both in the returned ``meta`` and in the row's ``driver_forecast``
    block. A second application is refused. An unavailable or horizon-mismatched forecast
    leaves the assumptions untouched and records the refusal in ``meta``.

    ``meta`` records ``applied``, ``replaced``, ``refused``, ``already_applied``,
    ``prior_values``, ``prior_provenance``, ``new_values``, ``pair_id``, ``basis_kind`` and
    ``evidence_ids``. ``basis_kind`` is ``two_factor`` for a reconciled volume/price path or
    ``growth`` for a validated forward growth-guidance path.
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
        "basis_kind": forecast.get("basis_kind"),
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
    basis_kind = forecast.get("basis_kind")
    source = "; ".join(str(item.get("source")) for item in forecast.get("basis") or [] if item.get("source"))
    row["values"] = new_values
    row["provenance"] = "derived_calculation"
    row["evidence_ids"] = list(forecast.get("evidence_ids") or [])
    if pair_ids:
        row["rationale"] = f"Revenue growth derived from reconciled two-factor operating drivers ({', '.join(pair_ids)}); sourced forward volume and price paths, not historical extrapolation."
        row["mechanism"] = "two-factor operating driver path: revenue_t = volume_t x price_t reconciled to reported segment revenue"
        row["uncertainty"] = {"basis": "two-factor operating driver forecast", "pair_ids": pair_ids, "sources": source or None}
    else:
        row["rationale"] = (
            "Revenue growth sourced from validated forward growth guidance (reported revenue growth or FX-neutral growth plus a validated FX effect); historical driver trends are not extrapolated."
        )
        row["mechanism"] = "growth-based operating driver path: revenue_growth_t taken from validated forward growth guidance"
        row["uncertainty"] = {"basis": "growth-based operating driver forecast", "pair_ids": [], "sources": source or None}
    row["driver_forecast"] = {
        "applied": True,
        "basis_kind": basis_kind,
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
            "basis_kind": basis_kind,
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
    segment = _segment_for_record(text, record, metadata, segment_names)
    candidates: list[_Candidate] = []
    for kind, patterns, context_terms in _PATTERN_GROUPS:
        for fact in _collect_facts(text, patterns, kind, record_scale):
            if context_terms is not None and not _has_context(text, fact.start, fact.end, context_terms):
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
            else:
                scale_word = str(groups.get("scale") or "").strip().lower()
                if scale_word:
                    scale = _SCALE_FACTORS[scale_word]
                    scale_source = "explicit_word"
                    scale_text = scale_word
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
    if kind not in _MONETARY_KINDS:
        return None
    window = text[max(0, start - 80) : min(len(text), end + 80)].lower()
    if re.search(r"constant[-\s]?currency|fx[-\s]?neutral|f/x[-\s]?neutral|foreign[-\s]?exchange[-\s]?neutral", window):
        return "constant_currency"
    return "reported"


def _unit_for_fact(kind: str, text: str, start: int, end: int) -> str | None:
    if kind not in {"volume", "reserves", "price"}:
        return None
    window = text[max(0, start - 24) : min(len(text), end + 24)].lower()
    if kind in {"volume", "reserves"}:
        per_day = bool(re.search(r"\bper\s+day\b|/\s*(?:d|day)\b|\ba\s+day\b", window))
        boe = "boe" in window
        if per_day:
            return "boe/day" if boe else "barrels/day"
        return "boe" if boe else "barrels"
    if re.search(r"\bper\s+barrel\b|/\s*bbl\b|\bper\s+bbl\b", window):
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
) -> _Candidate:
    period = record_period or _nearest_period(text, fact.start)
    period_explicit = period is not None
    period = period or cutoff
    basis = _detect_basis(text, fact.start, fact.end, fact.kind)
    currency = _normalise_currency(fact.currency or record_currency) if fact.kind in _MONETARY_KINDS else None
    unit = fact.unit or _DRIVER_UNITS[fact.kind]
    period_type = _detect_period_type(text, fact.start, fact.end, fact.kind)
    currency_basis = _detect_currency_basis(text, fact.start, fact.end, fact.kind)
    limitations: list[str] = []
    status = "validated"
    reason: str | None = None

    if period_explicit and period > cutoff:
        limitations.append(f"period_end {period.isoformat()} is after as_of {cutoff.isoformat()}; forward-dated values are not historical operating drivers")
        status = "qualitative"
    if not period_explicit:
        limitations.append(f"driver period is not explicitly stated; period_end defaults to as_of {cutoff.isoformat()} and the value is not fully validated")
        status = _downgrade(status, _incomplete_status(fact.kind))
    if fact.kind in _STOCK_COUNT_KINDS and basis == "unstated":
        limitations.append("count basis (average vs ending) is not stated; the count cannot be validated for a two-factor path")
        status = _downgrade(status, _incomplete_status(fact.kind))
    if segment is None and len(segment_names) > 1:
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
    elif fact.kind not in _RATE_KINDS and fact.kind not in _BPS_KINDS and (fact.value < 0 or not math.isfinite(fact.value)):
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
    if kind in {"arpu", "arm", "price"}:
        return "average" if "average" in window else "period"
    if kind == "occupancy":
        return "average" if "average" in window else "point_in_time"
    if kind == "take_rate":
        return "annual" if re.search(r"fiscal|full[-\s]?year|annual", window) else "period"
    if kind == "backlog":
        return "point_in_time"
    if kind in {"revenue_growth", "volume_growth", "price_growth", "fx_neutral_growth", "same_store_sales", "loan_growth", "margin_change", "fx"}:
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
    driving = [candidate for candidate in candidates if candidate.value is not None and candidate.status in {"validated", "partial", "qualitative"}]
    refused = [candidate for candidate in candidates if candidate.value is None]
    grouped: dict[tuple, list[_Candidate]] = {}
    for candidate in driving:
        key = (
            candidate.kind,
            candidate.segment,
            candidate.period_end,
            candidate.basis,
            candidate.unit or _DRIVER_UNITS[candidate.kind],
            candidate.period_type or "",
            candidate.currency_basis or "",
        )
        grouped.setdefault(key, []).append(candidate)

    drivers: list[dict] = []
    refusals: list[dict] = []
    for key in sorted(grouped, key=lambda item: (item[0], item[1] or "", item[2], item[3], item[4], item[5], item[6])):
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
                candidate.unit or _DRIVER_UNITS[candidate.kind],
                candidate.period_type or "",
                candidate.currency_basis or "",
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
    merged.limitations = _dedupe(merged.limitations)
    return merged


def _candidate_to_driver(candidate: _Candidate) -> OperatingDriver:
    return OperatingDriver(
        driver_id=_driver_id(
            (
                candidate.kind,
                candidate.segment,
                candidate.period_end,
                candidate.basis,
                candidate.unit or _DRIVER_UNITS[candidate.kind],
                candidate.period_type or "",
                candidate.currency_basis or "",
            ),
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
    )


def _driver_sort_key(driver: dict) -> tuple:
    return (
        driver["kind"],
        driver["segment"] or "",
        driver["period_end"],
        driver["basis"],
        driver.get("period_type") or "",
        driver.get("currency_basis") or "",
        driver["status"],
        driver["driver_id"],
    )


def _driver_qualifier(period_type: str | None, currency_basis: str | None) -> str:
    parts: list[str] = []
    if period_type and period_type != "annual":
        parts.append(period_type)
    if currency_basis == "constant_currency":
        parts.append(currency_basis)
    return "_".join(parts)


def _driver_id(key: tuple, suffix: str) -> str:
    kind, segment, period_end, basis = key[:4]
    period_type = key[5] if len(key) > 5 else None
    currency_basis = key[6] if len(key) > 6 else None
    parts = [kind, _slug(segment or "consolidated"), period_end, _slug(basis)]
    qualifier = _driver_qualifier(period_type, currency_basis)
    if qualifier:
        parts.append(_slug(qualifier))
    parts.append(_slug(suffix))
    return ":".join(parts)


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value).lower()).strip("_") or "na"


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


def _growth_forecast(drivers: dict, history: list[dict], horizon: int, forward_guidance, limitations: list[str]) -> tuple[dict | None, dict | None]:
    limitations = list(limitations)
    base = _growth_base(drivers, history)
    if base is None:
        return None, _refusal("base_revenue_unavailable", "a growth-based forecast requires historical revenue or a validated revenue driver to anchor the path", stage="forecast")
    base_revenue, base_year, base_currency = base
    start_year = base_year + 1

    reported, reported_refusal = _resolve_growth_component(forward_guidance, "revenue_growth", horizon, start_year)
    if reported is not None:
        rates = [float(value) for value in reported["values"]]
        growth_kind = "revenue_growth"
        source = reported["source"]
        evidence_ids = set(reported["evidence_ids"])
        basis_rows = [{"year": start_year + offset, "growth": round(rate, 10), "growth_kind": "revenue_growth", "source": source} for offset, rate in enumerate(rates)]
        limitations.append("revenue growth is sourced from validated forward revenue-growth guidance; forward volume/price values are not fabricated and historical trends are not extrapolated")
    else:
        neutral, _neutral_refusal = _resolve_growth_component(forward_guidance, "fx_neutral_growth", horizon, start_year)
        if neutral is None:
            searched_keys = sorted(forward_guidance) if isinstance(forward_guidance, dict) else []
            return None, reported_refusal or _refusal(
                "missing_forward_growth_basis",
                f"no validated forward revenue_growth or fx_neutral_growth basis is available (forward_guidance keys: {searched_keys}); forward growth, volume and price are not fabricated",
                stage="forecast",
            )
        fx, fx_refusal = _resolve_growth_component(forward_guidance, "fx", horizon, start_year)
        if fx_refusal is not None:
            return None, fx_refusal
        if fx is not None:
            rates = [round((1.0 + float(neutral_rate)) * (1.0 + float(fx_rate)) - 1.0, 10) for neutral_rate, fx_rate in zip(neutral["values"], fx["values"], strict=True)]
            growth_kind = "fx_neutral_growth+fx"
            source = f"fx_neutral_growth: {neutral['source']}; fx: {fx['source']}"
            evidence_ids = set(neutral["evidence_ids"]) | set(fx["evidence_ids"])
            basis_rows = [{"year": start_year + offset, "growth": rate, "growth_kind": growth_kind, "source": source} for offset, rate in enumerate(rates)]
            limitations.append("revenue growth combines validated FX-neutral forward growth with a separately validated FX effect; no component is fabricated")
        else:
            rates = [float(value) for value in neutral["values"]]
            growth_kind = "fx_neutral_growth"
            source = neutral["source"]
            evidence_ids = set(neutral["evidence_ids"])
            basis_rows = [{"year": start_year + offset, "growth": round(rate, 10), "growth_kind": "fx_neutral_growth", "source": source} for offset, rate in enumerate(rates)]
            limitations.append("revenue growth is sourced from validated FX-neutral forward growth; no FX effect was supplied, so zero FX is not assumed as a sourced component")

    return (
        {
            "available": True,
            "revenue_growth": [round(float(value), 10) for value in rates],
            "basis": basis_rows,
            "basis_kind": "growth",
            "refusals": [],
            "limitations": _dedupe(limitations),
            "pair_id": None,
            "pair_ids": [],
            "segment": None,
            "segments": None,
            "base_revenue": round(base_revenue, 6),
            "base_year": base_year,
            "currency": base_currency,
            "evidence_ids": sorted(evidence_ids),
        },
        None,
    )


def _growth_base(drivers: dict, history: list[dict]) -> tuple[float, int, str | None] | None:
    latest = _latest_history_revenue(history)
    if latest is not None and latest[1] > 0:
        return latest[1], latest[0].year, None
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
    if len(entries) > 1:
        return None, _refusal("ambiguous_forward_path", f"multiple forward {kind} growth paths match the consolidated forecast", stage="forecast", kind=kind, factor="growth")
    entry = entries[0]
    status = str(entry.get("status") or "").strip().lower()
    source = str(entry.get("source") or "").strip()
    if status != "validated" or not source:
        return None, _refusal(
            "forward_path_not_validated",
            f"forward {kind} growth basis must carry status='validated' and a non-empty source (got status={status or 'missing'!r})",
            stage="forecast",
            kind=kind,
            factor="growth",
        )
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
    }, None


def _growth_values(entry: dict, horizon: int, start_year: int) -> tuple[list[float] | None, str | None]:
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
