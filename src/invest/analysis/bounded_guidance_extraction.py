"""Bounded AI extraction for guidance and operating KPIs (ai_optimization.md §3.2).

Deterministic extraction runs first. Only when it misses a decision-relevant figure
*in already-acquired, subject-owned primary evidence* may a bounded model call
propose candidate facts; those facts are then independently re-verified in trusted
code and projected through the existing validators (the promise-ledger/guidance
builder for commitments, the operating-driver candidate validator for KPIs).
Missing guidance alone never triggers a call: without primary text there is no
source to bind a quote to, and the generic validated-extraction gate
(:func:`invest.analysis.research_loop.make_validated_extraction_adapter`) would
reject everything anyway.

Fact schema (model-controlled; every field is re-derived from the quote/registry
by :func:`verify_guidance_facts` / :func:`verify_driver_facts`)::

    {
      "evidence_id": str,          # primary registry record to cite
      "quote": str,                # exact substring of that record's text
      "source_document": str,      # must match a registry source field
      "metric": str,               # guidance metric (or driver "kind")
      "period": str,               # fiscal label: FY2027 / Q32027 / FY 2027 ...
      "date": "YYYY-MM-DD",        # publication date; must equal the registry stamp
      "scope": str,                # subject id, or the segment name when segmented
      "segment": str | None,
      "currency": str | None,      # required for absolute-currency metrics
      "unit": str,                 # printed scale/unit token: pct, bn, million, ...
      "actual_vs_guidance": "actual" | "guidance",
      "accounting_basis": "reported" | "gaap" | "adjusted" | "non_gaap" | None,
      "basis": str | None,         # guidance only: fx_neutral / yoy / reported
      "value": float | None,       # printed number in the quote (single value)
      "low": float | None,         # printed range/bound endpoint
      "high": float | None,
      "bound": "min" | "max" | None,
      "is_revision": bool,         # guidance only: this range revises a prior range
      "prior_low": float | None,   # guidance only: printed prior range being revised
      "prior_high": float | None,
    }

Numbers are *printed* values: ``10`` with unit ``pct`` for "10%", ``55.5`` with
unit ``bn`` for "$55.5 billion". Projectors convert them to each downstream
validator's stored convention (fractions for guidance rates, millions for
guidance levels, absolute values for drivers).

Binding rules (fail closed, all re-derived — model assertions are never trusted):
exact squashed quote in the primary record; primary kind + subject ownership;
publication date equals the registry stamp and is on/before ``as_of``; metric
alias, fiscal-period mention, segment/scope token, currency token (or the
record's explicit reporting currency), scale/unit token, GAAP-vs-adjusted marker
and actual-vs-outlook marker all present in the quote and consistent with the
fact; every printed number matches a quote number token (period years excluded)
near both the metric alias and the period mention; range endpoints are near
each other; one-sided bounds need an explicit bound marker in the quote.

Projected rows are comparator evidence only: ``forecast_adoption`` is always
``False`` and deterministic rows are preserved (revisions append, conflicts are
recorded without overwriting). The orchestrator rebuilds deterministic guidance
and drivers after the research loop for forecast adoption; the
``*_extraction`` payloads plus :func:`rebuild_guidance_with_extracted_commitments`
and :func:`merge_extracted_driver_facts` let it surface the verified fallback
rows for comparison without feeding them to forecast hints/adoption.
"""

# pylint: disable=too-many-lines

from __future__ import annotations

import copy
import json
import re
from datetime import date, datetime

from ..ai.pricing import compute_cost_usd, usd_to_eur
from ..ai.provider import resolve_ai_task_config
from ..resources import data_json
from .evidence_scope import SUBJECT, classify_evidence_scope
from .operating_drivers import DRIVER_KINDS, merge_extracted_driver_facts

__all__ = [
    "GUIDANCE_COUNT_METRICS",
    "GUIDANCE_METRICS",
    "GUIDANCE_PCT_METRICS",
    "PRIMARY_EVIDENCE_KINDS",
    "ai_disclosure_extractor",
    "derive_driver_targets",
    "derive_guidance_targets",
    "guidance_extraction_eligible",
    "has_unmatched_revision_cue",
    "make_guidance_extraction_callback",
    "make_operating_driver_extraction_callback",
    "primary_support_evidence",
    "project_guidance_facts",
    "project_operating_driver_facts",
    "rebuild_guidance_with_extracted_commitments",
    "support_envelope",
    "verify_driver_facts",
    "verify_guidance_facts",
]

# Acquired primary text only: SEC filing/earnings-release/issuer press-release
# excerpts. Earnings-call transcripts, discovery headlines and news snippets are
# deliberately excluded — they are not the primary document the figure lives in.
PRIMARY_EVIDENCE_KINDS = frozenset({"filing_excerpt", "earnings_release_excerpt", "press_release_excerpt"})

_GUIDANCE_RULES = data_json("analysis/guidance_rules.json")
GUIDANCE_METRICS = frozenset(_GUIDANCE_RULES["guidance_to_model_metric"]) | {
    "net_income",
    "affo",
    "ffo",
    "affo_per_share",
    "ffo_per_share",
    "cloud_revenue",
}
GUIDANCE_PCT_METRICS = frozenset(_GUIDANCE_RULES["pct_metrics"]) | {
    "net_charge_off_rate",
    "same_store_rent_growth",
    "operating_expense_growth",
    "occupancy",
}
GUIDANCE_COUNT_METRICS = frozenset({"share_count", "diluted_share_count"})

_DRIVER_DATA = data_json("analysis/operating_driver_units.json")
_DRIVER_RATE_KINDS = frozenset(_DRIVER_DATA["rate_kinds"]) | frozenset(_DRIVER_DATA["ratio_kinds"]) | frozenset(_DRIVER_DATA["bps_kinds"])
_DRIVER_MONETARY_KINDS = frozenset(_DRIVER_DATA["monetary_kinds"])
_DRIVER_STOCK_KINDS = frozenset(_DRIVER_DATA["stock_count_kinds"])
_CURRENCY_CODES = tuple(_DRIVER_DATA["currency_codes"])

_PCT_LIKE_UNITS = frozenset({"pct", "%", "percent", "percentage", "fraction"})
_SCALE_UNIT_TOKENS = {
    "bn": ("billion", "bn", "b"),
    "billion": ("billion", "bn", "b"),
    "b": ("billion", "bn", "b"),
    "mn": ("million", "mn", "m"),
    "million": ("million", "mn", "m"),
    "m": ("million", "mn", "m"),
    "k": ("thousand", "k"),
    "thousand": ("thousand", "k"),
    "trillion": ("trillion", "tn"),
    "tn": ("trillion", "tn"),
}
_SCALE_TO_MILLIONS = {"bn": 1000.0, "billion": 1000.0, "b": 1000.0, "mn": 1.0, "million": 1.0, "m": 1.0, "k": 0.001, "thousand": 0.001, "trillion": 1_000_000.0, "tn": 1_000_000.0}
_BOUND_ALIASES = {"min": "min", "at_least": "min", "atleast": "min", "max": "max", "at_most": "max", "atmost": "max"}

_I = re.IGNORECASE
_NUMBER_RE = re.compile(r"-?\d[\d,]*(?:\.\d+)?")
_QUARTER_WORDS = {"first": 1, "second": 2, "third": 3, "fourth": 4}

_METRIC_ALIASES = {
    "eps": r"\beps\b|earnings per share",
    "fcf": r"free cash flow|\bfcf\b",
    "capex": r"capex|capital expenditures?",
    "arr": r"\barr\b|annual recurring revenue",
    "tax_rate": r"tax rate",
    "share_count": r"share count|shares outstanding|weighted[- ]average shares",
    "diluted_share_count": r"diluted (?:share|shares)|shares outstanding|share count",
    "arpu": r"\barpu\b|average revenue per (?:user|subscriber|customer)",
    "arm": r"\barm\b|average revenue per member",
    "nim": r"net interest margin|\bnim\b",
    "rpo": r"\brpo\b|remaining performance obligations?",
    "cet1_ratio": r"\bcet1\b|common equity tier\s*1",
    "rote": r"\brote\b|return on tangible",
    "same_property_noi": r"same[- ]property (?:noi|net operating income)",
    "ai_revenue": r"(?:ai|artificial intelligence)(?:[- ]related)? revenues?|revenues? from (?:ai|artificial intelligence)",
    "ai_revenue_share": r"(?:ai|artificial intelligence) revenues? share|ai share of (?:total )?revenues?",
    "paid_seats": r"paid seats?",
    "customer_acquisition_cost": r"customer acquisition cost|\bcac\b|acquisition cost per customer",
    "contract_duration": r"contract (?:duration|term|length)",
    "sales_efficiency": r"sales efficiency|magic number",
    "net_retention": r"net (?:revenue )?retention|\bnrr\b",
    "gross_retention": r"gross (?:revenue )?retention|\bgrr\b",
    "take_rate": r"take[- ]rate",
    "load_factor": r"load factor",
    "available_seat_miles": r"available seat miles?|\basm\b",
    "revenue_passenger_miles": r"revenue passenger miles?|\brpm\b",
    "passenger_yield": r"passenger yield",
    "same_store_sales": r"(?:comparable|same[- ]store|comp) (?:store )?sales",
    "content_spend": r"content (?:spend|spending|outlays?)",
    "installed_base": r"installed base",
    "order_intake": r"order intake|orders? booked|bookings?",
    "customer_concentration": r"customer concentration|largest customer",
    "tenant_concentration": r"tenant concentration|largest tenant",
    "weighted_average_lease_term": r"(?:weighted[- ]average )?(?:lease term|lease expiry)",
    "weighted_average_debt_maturity": r"(?:weighted[- ]average )?(?:debt )?maturity",
    "tangible_book_value_per_share": r"tangible book value per share",
    "fuel_consumption": r"fuel (?:consumption|used|consumed)",
    "fuel_efficiency": r"fuel efficiency|miles per gallon|\bmpg\b",
}


# --- small deterministic helpers -------------------------------------------------------


def _date_text(value) -> str:
    if isinstance(value, (datetime, date)):
        return value.isoformat()[:10]
    return str(value or "")[:10]


def _registry_stamp(row: dict) -> str:
    """Authoritative publication stamp from top-level fields, else record metadata."""
    metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    return _date_text(
        row.get("available_at")
        or row.get("published_at")
        or row.get("published")
        or row.get("date")
        or row.get("filed")
        or metadata.get("available_at")
        or metadata.get("published_at")
        or metadata.get("published")
        or metadata.get("date")
        or metadata.get("filed")
        or ""
    )


def _record_currency(row: dict | None) -> str | None:
    if not isinstance(row, dict):
        return None
    metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    value = row.get("currency") or metadata.get("currency") or row.get("reporting_currency")
    return str(value).strip().upper() or None


def _squashed(text: str) -> str:
    return " ".join(str(text or "").split()).casefold()


def _as_int(value) -> int:
    try:
        return int(float(value)) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0
    except (TypeError, ValueError):
        return 0


def _as_float(value) -> float:
    try:
        return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0
    except (TypeError, ValueError):
        return 0.0


def _normalise_accounting_basis(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip().lower().replace("-", "_").replace(" ", "_")
    if not text:
        return None
    if text in {"adjusted", "non_gaap", "non_gaap_adjusted", "pro_forma"} or text.startswith("non_gaap") or text.startswith("non_ifrs"):
        return "non_gaap"
    if text in {"reported", "gaap", "us_gaap", "ifrs", "reported_gaap", "statutory"} or text.endswith("_gaap") or text.endswith("_ifrs") or text.startswith("gaap") or text.startswith("ifrs"):
        return "reported"
    return "other"


def _sentence_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    start = 0
    for match in re.finditer(r"[.!?](?=\s|$)", text):
        spans.append((start, match.end()))
        start = match.end()
    if start < len(text):
        spans.append((start, len(text)))
    return [(s, e) for s, e in spans if text[s:e].strip()]


# --- primary support + narrow envelope ---------------------------------------------------


def primary_support_evidence(evidence, *, subject_id, as_of) -> list[dict]:
    """Acquired subject-owned primary records eligible to support extraction.

    Primary kinds only (filing/earnings-release/issuer press-release excerpts —
    transcripts, headlines and news are excluded), affirmative subject ownership
    via :func:`classify_evidence_scope`, point-in-time on/before ``as_of``, with
    non-empty text. When ``subject_id`` is None each record's own ``company_id``
    is the ownership anchor (the adapter factory passes the orchestrator owner).
    """
    cutoff = _date_text(as_of)
    rows: list[dict] = []
    for record in evidence or []:
        if not isinstance(record, dict):
            continue
        if str(record.get("kind") or "").strip().lower() not in PRIMARY_EVIDENCE_KINDS:
            continue
        if not str(record.get("text") or "").strip():
            continue
        stamp = _registry_stamp(record)
        if cutoff and len(stamp) == 10 and stamp > cutoff:
            continue
        owner = str(subject_id).strip().lower() if subject_id else None
        if owner is None:
            metadata = record.get("metadata") if isinstance(record.get("metadata"), dict) else {}
            owner_value = record.get("company_id") or metadata.get("company_id")
            owner = str(owner_value).strip().lower() or None
        if owner is None:
            continue
        if classify_evidence_scope(record, subject_id=owner).ownership != SUBJECT:
            continue
        rows.append(record)
    return rows


def support_envelope(evidence, *, max_chars_per_record: int = 4000) -> list[dict]:
    """Narrow the model-visible text to sentences carrying figures or outlook cues.

    Same evidence ids/source fields as the registry rows (so exact quotes still
    validate against full registry text); records without any numeric sentence
    are dropped. This bounds tokens and the hallucination surface.
    """
    cue = re.compile(r"\d|expect|guidance|outlook|target|forecast|revis|silent|\bwill\b", _I)
    out: list[dict] = []
    for record in evidence or []:
        if not isinstance(record, dict):
            continue
        text = str(record.get("text") or "")
        kept = [text[s:e].strip() for s, e in _sentence_spans(text) if cue.search(text[s:e])]
        joined = " ".join(kept)[: max(0, int(max_chars_per_record))]
        if not joined.strip():
            continue
        out.append({**record, "text": joined})
    return out


# --- quote binding primitives --------------------------------------------------------------


def _period_mentions(quote: str) -> list[tuple[str, int, int]]:
    """Canonical fiscal-period mentions found in the quote: ``(label, start, end)``."""
    mentions: list[tuple[str, int, int]] = []
    covered: list[tuple[int, int]] = []

    def add(label: str, start: int, end: int) -> None:
        if any(start < c_end and c_start < end for c_start, c_end in covered):
            return
        covered.append((start, end))
        mentions.append((label, start, end))

    for match in re.finditer(r"\bQ([1-4])\s*(?:FY\s?|fiscal\s+year\s*)?(\d{4})\b", quote, _I):
        add(f"Q{match.group(1)}{match.group(2)}", match.start(), match.end())
    for match in re.finditer(r"\b(first|second|third|fourth)\s+quarter(?:\s+of)?(?:\s+fiscal)?(?:\s+year)?\s*(\d{4})\b", quote, _I):
        add(f"Q{_QUARTER_WORDS[match.group(1).lower()]}{match.group(2)}", match.start(), match.end())
    for match in re.finditer(r"\b(?:FY|fiscal\s+year|full[- ]year|calendar\s+year)\s*(\d{4})\b", quote, _I):
        add(f"FY{match.group(1)}", match.start(), match.end())
    for match in re.finditer(r"\b(20\d{2})\b", quote):
        add(f"FY{match.group(1)}", match.start(), match.end())
    mentions.sort(key=lambda item: item[1])
    return mentions


def _period_expectation(value) -> tuple[str, int, int | None] | None:
    """Canonical ``(label, year, quarter|None)`` for a fact period (label or ISO date)."""
    if value is None:
        return None
    text = str(value).strip()
    iso = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", text)
    if iso:
        year, month = int(iso.group(1)), int(iso.group(2))
        if month in (3, 6, 9, 12) and int(iso.group(3)) >= 28:
            quarter = month // 3
            return (f"Q{quarter}{year}", year, quarter)
        return (f"FY{year}", year, None)
    mentions = _period_mentions(text)
    if mentions:
        label = mentions[0][0]
        quarter_match = re.fullmatch(r"Q([1-4])(\d{4})", label)
        if quarter_match:
            return (label, int(quarter_match.group(2)), int(quarter_match.group(1)))
        return (label, int(label[2:]), None)
    return None


def _alias_span(quote: str, metric: str) -> tuple[int, int] | None:
    pattern = _METRIC_ALIASES.get(metric)
    if pattern:
        match = re.search(pattern, quote, _I)
        return (match.start(), match.end()) if match else None
    words = [word.rstrip("s") for word in metric.split("_") if len(word) > 2]
    lowered = quote.lower()
    spans = []
    for word in words:
        match = re.search(rf"\b{re.escape(word)}", lowered)
        if match is None:
            return None
        spans.append((match.start(), match.end()))
    return min(spans) if spans else None


def _span_distance(a: tuple[int, int], b: tuple[int, int]) -> int:
    if a[1] <= b[0]:
        return b[0] - a[1]
    if b[1] <= a[0]:
        return a[0] - b[1]
    return 0


def _nearest_marker(quote: str, anchor: int, patterns: list[tuple[str, str]], window: int) -> str | None:
    """Label of the marker (regex, label) nearest ``anchor`` within ``window`` chars."""
    best: tuple[int, str] | None = None
    for pattern, label in patterns:
        for match in re.finditer(pattern, quote, _I):
            center = (match.start() + match.end()) // 2
            distance = abs(center - anchor)
            if distance <= window and (best is None or distance < best[0]):
                best = (distance, label)
    return best[1] if best else None


def _accounting_marker(quote: str, anchor: int) -> str | None:
    return _nearest_marker(
        quote,
        anchor,
        [
            (r"\bnon[- ]?gaap\b|\badjusted\b|\bpro[ ]forma\b", "non_gaap"),
            (r"\bgaap\b|\breported basis\b|\bas reported\b", "reported"),
        ],
        window=90,
    )


def _outlook_marker(quote: str, anchor: int) -> str | None:
    return _nearest_marker(
        quote,
        anchor,
        [
            (r"\bexpect(?:s|ed|ing|ations?)?\b|\bguidance\b|\boutlook\b|\btargets?\b|\bforecast(?:s|ed)?\b|\banticipat\w*\b|\bprojected\b|\bwill\b|\bplans?\b", "guidance"),
            (r"\breported\b|\bactual(?:s)?\b|\bwas\b|\bwere\b|\breached\b|\bended\b|\bgrew\b|\bincreased\b|\bdeclined\b|\btotaled\b|\bdelivered\b|\bachieved\b|\bposted\b|\brecorded\b", "actual"),
        ],
        window=100,
    )


def _fx_marker(quote: str, anchor: int) -> bool:
    return _nearest_marker(quote, anchor, [(r"constant[- ]currency|fx[- ]neutral|f/x[- ]neutral|foreign[- ]exchange[- ]neutral|on an? (?:fx|f/x) basis", "fx")], window=100) == "fx"


def _revision_cue_near(quote: str, anchor: int, window: int = 120) -> bool:
    return _nearest_marker(quote, anchor, [(r"\brevis\w*\b|\brais(?:e|ed|ing)?\b|\blower(?:ed|s)?\b|\bupdat\w*\b|\bpreviously\b|\bprior guidance\b", "revision")], window=window) == "revision"


def _quote_currencies(quote: str) -> set[str]:
    found: set[str] = set()
    for code in _CURRENCY_CODES:
        if re.search(rf"\b{code}\b", quote):
            found.add(code)
    if "$" in quote:
        found.add("USD")
    if "€" in quote:
        found.add("EUR")
    if "£" in quote:
        found.add("GBP")
    if "¥" in quote:
        found.update({"JPY", "CNY"})
    return found


def _bound_marker_ok(quote: str, span: tuple[int, int], bound: str) -> bool:
    start, end = span
    before = quote[max(0, start - 56) : start].lower()
    after = quote[end : end + 40].lower()
    if bound == "min":
        return bool(re.search(r"(?:at least|minimum of|no less than|more than|greater than|in excess of|at minimum)\s*$", before.strip()) or re.match(r"\s*(?:or more|or greater|and above|\+)", after))
    return bool(re.search(r"(?:at most|maximum of|no more than|less than|up to|at maximum)\s*$", before.strip()) or re.match(r"\s*(?:or less|or fewer|and below)", after))


def _unit_bound(quote: str, spans: list[tuple[int, int]], unit: str) -> bool:  # pylint: disable=too-many-return-statements
    """Whether the printed unit/scale token is bound to one of the number spans."""
    if not spans:
        return False
    u = str(unit or "").strip().casefold()
    if u in _PCT_LIKE_UNITS:
        lowered = quote.lower()
        if "%" in quote or "percent" in lowered:
            return True
        return bool(re.search(rf"\b{re.escape(u)}\b", lowered))
    if "/" in u:
        denominator = u.split("/", 1)[1].strip()
        tokens = [denominator, denominator.rstrip("s"), "subscriber", "member", "customer", "unit", "barrel", "boe", "bbl", "share", "passenger"]
        lowered = quote.lower()
        return any(re.search(rf"\b{re.escape(token)}\b", lowered) for token in tokens if token)
    if u in _SCALE_UNIT_TOKENS:
        tokens = _SCALE_UNIT_TOKENS[u]
        for start, end in spans:
            window = quote[max(0, start - 24) : min(len(quote), end + 48)]
            if any(re.search(rf"\b{re.escape(token)}\b", window, _I) for token in tokens):
                return True
        return False
    if u.endswith("_m") or u == "m":
        return _unit_bound(quote, spans, "million")
    lowered = quote.lower()
    return bool(re.search(rf"\b{re.escape(u.rstrip('s'))}", lowered))


def _bind_number(quote: str, raw_value, *, alias: tuple[int, int] | None, period_spans: list[tuple[int, int]], period_mention_spans: list[tuple[int, int]]) -> tuple[int, int] | None:
    """Quote span of the token printing ``raw_value`` near alias+period, or None."""
    if isinstance(raw_value, bool) or not isinstance(raw_value, (int, float)):
        return None
    printed = abs(float(raw_value))
    best: tuple[tuple[int, int], tuple[int, int]] | None = None
    for match in _NUMBER_RE.finditer(quote):
        try:
            number = float(match.group(0).replace(",", ""))
        except ValueError:
            continue
        if abs(number - printed) > max(1e-9, printed * 1e-9):
            continue
        span = (match.start(), match.end())
        if any(span[0] < p_end and p_start < span[1] for p_start, p_end in period_spans) and re.fullmatch(r"20\d{2}", match.group(0).replace(",", "")):
            continue
        alias_distance = _span_distance(span, alias) if alias else 0
        period_distance = min((_span_distance(span, mention) for mention in period_mention_spans), default=0)
        key = (alias_distance, period_distance)
        if best is None or key < best[0]:
            best = (key, span)
    if best is None:
        return None
    (alias_distance, period_distance), span = best
    if alias is not None and alias_distance > 100:
        return None
    if period_mention_spans and period_distance > 160:
        return None
    if float(raw_value) < 0 and not quote[span[0] : span[1]].startswith("-"):
        window = quote[max(0, span[0] - 48) : span[0]].lower()
        if not re.search(r"declin|down|fell|contract|lower|negativ|-|loss", window):
            return None
    return span


# --- fact verification ---------------------------------------------------------------------


def _verify_facts(  # pylint: disable=too-many-locals,too-many-branches,too-many-statements,too-many-return-statements
    facts, *, registry_rows, subject_id, as_of, stage: str, allowed_metrics=None
) -> tuple[list[dict], list[dict]]:
    """Fail-closed independent verification shared by guidance/driver facts."""
    registry: dict[str, dict] = {}
    for row in registry_rows or []:
        if isinstance(row, dict) and row.get("evidence_id"):
            registry[str(row["evidence_id"])] = row
    cutoff = _date_text(as_of)
    allowed = {str(item).strip().lower() for item in allowed_metrics} if allowed_metrics else None
    valid: list[dict] = []
    rejections: list[dict] = []
    seen: set[tuple] = set()
    for raw in facts or []:
        if not isinstance(raw, dict):
            rejections.append({"evidence_id": None, "metric": None, "reasons": ["malformed_row"], "resolution_kind": "insufficient_evidence"})
            continue
        reasons: list[str] = []
        fact = dict(raw)
        evidence_id = str(fact.get("evidence_id") or "").strip()
        reg = registry.get(evidence_id) if registry_rows is not None else None
        if registry_rows is not None and not evidence_id:
            reasons.append("missing_evidence_id")
        elif registry_rows is not None and reg is None:
            reasons.append("source_mismatch:evidence_not_in_registry")
        quote = str(fact.get("quote") or fact.get("text") or "")
        if not quote.strip():
            reasons.append("missing_exact_quote")
        metric = str(fact.get("metric") or fact.get("kind") or fact.get("factor_id") or "").strip().lower()
        if not metric:
            reasons.append("missing_metric")
        date_text = _date_text(fact.get("date") or fact.get("available_at") or fact.get("published_at"))
        if len(date_text) != 10 or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_text):
            reasons.append("missing_or_invalid_date")
        elif cutoff and date_text > cutoff:
            reasons.append("date_after_as_of")
        effective_subject = str(subject_id).strip().lower() if subject_id else None
        stamp = ""
        record_currency = _record_currency(reg) if reg else None
        if reg is not None:
            kind = str(reg.get("kind") or "").strip().lower()
            if kind not in PRIMARY_EVIDENCE_KINDS:
                reasons.append(f"source_mismatch:non_primary_kind:{kind or 'missing'}")
            owner = effective_subject
            if owner is None:
                metadata = reg.get("metadata") if isinstance(reg.get("metadata"), dict) else {}
                owner_value = reg.get("company_id") or metadata.get("company_id")
                owner = str(owner_value).strip().lower() or None
            if owner is None or classify_evidence_scope(reg, subject_id=owner).ownership != SUBJECT:
                reasons.append("source_mismatch:foreign_owner")
            else:
                effective_subject = owner
            stamp = _registry_stamp(reg)
            if cutoff and len(stamp) == 10 and stamp > cutoff:
                reasons.append("source_after_as_of")
            if len(stamp) == 10 and date_text != stamp:
                reasons.append("date_mismatch_registry")
            if quote.strip() and _squashed(quote) not in _squashed(str(reg.get("text") or "")):
                reasons.append("source_mismatch:quote_not_in_source_text")
            source_doc = fact.get("source_document") or fact.get("source_url") or fact.get("url") or fact.get("document_id")
            if not source_doc:
                reasons.append("missing_source_document")
            else:
                reg_sources = {str(reg[field]) for field in ("source_document", "source_url", "url", "document_id") if reg.get(field)}
                if not reg_sources:
                    reasons.append("source_mismatch:source_document_unverifiable")
                elif str(source_doc) not in reg_sources:
                    reasons.append("source_mismatch:source_document")
        # Vocabulary.
        if metric:
            if stage == "guidance" and metric not in GUIDANCE_METRICS:
                reasons.append("unsupported_metric")
            if stage == "driver" and metric not in DRIVER_KINDS:
                reasons.append("unsupported_driver_kind")
            if allowed is not None and metric not in allowed:
                reasons.append("metric_not_targeted")
        # Period binding.
        expectation = _period_expectation(fact.get("period") or fact.get("period_end") or fact.get("fiscal_period"))
        mentions = _period_mentions(quote) if quote.strip() else []
        matching_mentions: list[tuple[str, int, int]] = []
        if expectation is None:
            reasons.append("missing_or_invalid_period")
        elif not mentions:
            reasons.append("period_not_in_quote")
        else:
            matching_mentions = [m for m in mentions if m[0] == expectation[0]]
            if not matching_mentions:
                reasons.append("period_mismatch_quote")
        # Scope / segment binding.
        segment = fact.get("segment")
        segment = str(segment).strip() if segment is not None and str(segment).strip() else None
        scope = str(fact.get("scope") or fact.get("company_id") or "").strip()
        if not scope and effective_subject:
            scope = effective_subject
        if not scope:
            reasons.append("missing_scope")
        if segment:
            if _squashed(segment) not in _squashed(quote) and not all(word in quote.lower() for word in segment.lower().replace("-", " ").split()):
                reasons.append("segment_not_in_quote")
            if scope.casefold() != segment.casefold() and effective_subject and scope.casefold() != effective_subject:
                reasons.append("scope_mismatch_segment")
        elif effective_subject and scope.casefold() != effective_subject:
            reasons.append("scope_mismatch_subject")
        alias = _alias_span(quote, metric) if metric and quote.strip() else None
        if metric and quote.strip() and alias is None:
            reasons.append("metric_not_in_quote")
        # Numbers.
        is_guidance = stage == "guidance"
        bound = _BOUND_ALIASES.get(str(fact.get("bound") or "").strip().casefold()) if str(fact.get("bound") or "").strip() else None
        if str(fact.get("bound") or "").strip() and bound is None:
            reasons.append("invalid_bound")
        low_raw, high_raw = fact.get("low"), fact.get("high")
        value_raw = fact.get("value", fact.get("amount"))
        entries: list[tuple[str, object]] = []
        if value_raw is not None:
            entries.append(("value", value_raw))
        if low_raw is not None:
            entries.append(("low", low_raw))
        if high_raw is not None:
            entries.append(("high", high_raw))
        if not entries:
            reasons.append("missing_value_or_range")
        if bound is not None and (low_raw is None) == (high_raw is None) and value_raw is None:
            reasons.append("invalid_bound")
        if bound is None and (low_raw is None) != (high_raw is None):
            reasons.append("missing_bound_for_one_sided_range")
        if is_guidance:
            if low_raw is not None and high_raw is not None and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (low_raw, high_raw)) and float(low_raw) > float(high_raw):
                reasons.append("range_order_invalid")
        elif low_raw is not None and high_raw is not None and value_raw is None:
            reasons.append("driver_range_requires_guidance_extraction")
        period_spans = [(start, end) for _label, start, end in mentions]
        period_mention_spans = [(start, end) for _label, start, end in matching_mentions]
        spans: dict[str, tuple[int, int]] = {}
        for label, entry_value in entries:
            if isinstance(entry_value, bool) or not isinstance(entry_value, (int, float)):
                reasons.append(f"invalid_{label}")
                continue
            span = _bind_number(quote, entry_value, alias=alias, period_spans=period_spans, period_mention_spans=period_mention_spans) if quote.strip() else None
            if span is None:
                reasons.append("invented_value_not_in_quote" if alias is not None and matching_mentions else "number_not_bound_to_metric_and_period")
            else:
                spans[label] = span
        if low_raw is not None and high_raw is not None and "low" in spans and "high" in spans and _span_distance(spans["low"], spans["high"]) > 80:
            reasons.append("range_endpoints_not_adjacent")
        anchor_span = spans.get("value") or spans.get("low") or spans.get("high")
        if "low" in spans and "high" in spans:
            anchor_span = ((spans["low"][0] + spans["high"][1]) // 2, (spans["low"][0] + spans["high"][1]) // 2)
        anchor = (anchor_span[0] + anchor_span[1]) // 2 if anchor_span else 0
        # Prior range (guidance revisions).
        prior_low_raw, prior_high_raw = fact.get("prior_low"), fact.get("prior_high")
        if prior_low_raw is not None or prior_high_raw is not None:
            for label, entry_value in (("prior_low", prior_low_raw), ("prior_high", prior_high_raw)):
                if entry_value is None:
                    continue
                if isinstance(entry_value, bool) or not isinstance(entry_value, (int, float)):
                    reasons.append(f"invalid_{label}")
                    continue
                if _bind_number(quote, entry_value, alias=alias, period_spans=period_spans, period_mention_spans=period_mention_spans) is None:
                    reasons.append("prior_range_not_in_quote")
        # Bound markers.
        if bound is not None:
            bound_span = spans.get("low") if bound == "min" else spans.get("high")
            if bound_span is not None and not _bound_marker_ok(quote, bound_span, bound):
                reasons.append("bound_marker_missing")
        # Accounting basis binding.
        detected_accounting = _accounting_marker(quote, anchor) if quote.strip() and anchor_span else None
        fact_accounting = _normalise_accounting_basis(fact.get("accounting_basis"))
        if detected_accounting is not None and fact_accounting != detected_accounting:
            reasons.append("accounting_basis_mismatch")
        elif (detected_accounting is None and fact_accounting == "non_gaap" and not (stage == "driver" and metric == "affo")) or (detected_accounting is None and fact_accounting == "other"):
            reasons.append("accounting_basis_unbound")
        normalised_accounting = detected_accounting if detected_accounting is not None else fact_accounting
        # Actual vs outlook binding.
        av_raw = str(fact.get("actual_vs_guidance") or "").strip().casefold()
        av_raw = {"actuals": "actual", "outlook": "guidance", "forecast": "guidance"}.get(av_raw, av_raw)
        detected_outlook = _outlook_marker(quote, anchor) if quote.strip() and anchor_span else None
        if av_raw not in {"actual", "guidance"}:
            reasons.append("missing_or_invalid_actual_vs_guidance")
        elif detected_outlook is None:
            reasons.append("actual_vs_outlook_unbound")
        elif detected_outlook != av_raw:
            reasons.append("actual_vs_outlook_mismatch")
        if is_guidance and av_raw == "actual":
            reasons.append("actual_fact_not_guidance")
        # FX basis binding (guidance).
        fact_basis = str(fact.get("basis") or "").strip().casefold().replace("-", "_").replace(" ", "_")
        if fact_basis == "constant_currency":
            fact_basis = "fx_neutral"
        has_fx = _fx_marker(quote, anchor) if quote.strip() and anchor_span else False
        if is_guidance:
            if has_fx and fact_basis != "fx_neutral":
                reasons.append("fx_basis_mismatch")
            elif fact_basis == "fx_neutral" and not has_fx:
                reasons.append("fx_basis_unbound")
        elif fact_basis == "fx_neutral" and not has_fx:
            reasons.append("fx_basis_unbound")
        # Revision cue binding.
        is_revision = fact.get("is_revision") is True
        if is_revision and is_guidance and prior_low_raw is None and prior_high_raw is None and not (anchor_span and _revision_cue_near(quote, anchor)):
            reasons.append("revision_cue_unbound")
        # Stock-count basis binding (drivers).
        if stage == "driver" and metric in _DRIVER_STOCK_KINDS and anchor_span:
            window = quote[max(0, anchor - 100) : anchor + 100].lower()
            if not re.search(r"average|ending|ended|period[- ]end|year[- ]end|as of|at the end|point[- ]in[- ]time", window):
                reasons.append("count_basis_unbound")
        # Currency / unit binding.
        unit_norm = str(fact.get("unit") or fact.get("currency_unit") or "").strip().casefold()
        currency_norm = str(fact.get("currency") or "").strip().upper() or None
        currency_required = metric not in GUIDANCE_PCT_METRICS and metric not in GUIDANCE_COUNT_METRICS if is_guidance else metric in _DRIVER_MONETARY_KINDS
        if currency_required and not currency_norm:
            reasons.append("missing_currency")
        if not unit_norm and not fact.get("currency_unit"):
            reasons.append("missing_unit")
        if currency_norm:
            detected_currencies = _quote_currencies(quote)
            if detected_currencies and currency_norm not in detected_currencies:
                reasons.append("currency_mismatch_quote")
            elif not detected_currencies and reg is not None and record_currency != currency_norm:
                reasons.append("currency_not_in_quote_or_record")
            elif not detected_currencies and reg is None and currency_required:
                # Projector re-verification without the registry: the adapter gate
                # already required a currency; quote-symbol binding was enforced
                # against the registry by the wrapper. Accept here.
                pass
            if record_currency and currency_norm != record_currency and not (detected_currencies and currency_norm in detected_currencies):
                reasons.append("currency_mismatch_record")
        bound_spans = [spans[label] for label in ("value", "low", "high") if label in spans]
        if unit_norm and bound_spans and not _unit_bound(quote, bound_spans, unit_norm):
            reasons.append("unit_not_in_quote")
        is_percent = any("%" in quote[span[1] : span[1] + 14] or "percent" in quote[span[1] : span[1] + 24].lower() for span in bound_spans)
        values_key = tuple(fact.get(label) for label in ("value", "low", "high", "prior_low", "prior_high"))
        dedupe_key = (evidence_id, metric, expectation[0] if expectation else "", scope.casefold(), av_raw, str(normalised_accounting), segment.casefold() if segment else "", bound, values_key)
        if not reasons and dedupe_key in seen:
            reasons.append("duplicate_fact")
        if reasons:
            rejections.append({"evidence_id": evidence_id or None, "metric": metric or None, "reasons": list(dict.fromkeys(reasons)), "resolution_kind": "insufficient_evidence"})
            continue
        seen.add(dedupe_key)
        normalised = {
            **fact,
            "metric": metric,
            "period": expectation[0] if expectation else fact.get("period"),
            "date": date_text,
            "scope": scope,
            "segment": segment,
            "currency": currency_norm,
            "unit": unit_norm,
            "actual_vs_guidance": av_raw,
            "accounting_basis": normalised_accounting,
            "basis": fact_basis or None,
            "is_percent_value": bool(is_percent),
        }
        if stage == "driver":
            normalised["kind"] = metric
        if bound is not None:
            normalised["bound"] = bound
        valid.append(normalised)
    return valid, rejections


def verify_guidance_facts(facts, *, registry_rows, subject_id, as_of, allowed_metrics=None) -> tuple[list[dict], list[dict]]:
    """Independently verify model-proposed guidance facts against primary records."""
    return _verify_facts(facts, registry_rows=registry_rows, subject_id=subject_id, as_of=as_of, stage="guidance", allowed_metrics=allowed_metrics)


def verify_driver_facts(facts, *, registry_rows, subject_id, as_of, allowed_kinds=None) -> tuple[list[dict], list[dict]]:
    """Independently verify model-proposed operating-driver facts against primary records."""
    return _verify_facts(facts, registry_rows=registry_rows, subject_id=subject_id, as_of=as_of, stage="driver", allowed_metrics=allowed_kinds)


# --- extraction-callback wrappers (depth/budget/support gates) ---------------------------


def _gate_result(kind: str, provenance: dict) -> dict:
    return {"candidate_facts": [], "requests": 0, "cost_eur": 0.0, "limitation_kind": kind, "provenance": provenance}


def _guidance_coverage_complete(state: dict, targets) -> bool:
    guidance = state.get("guidance") if isinstance(state, dict) else None
    guidance = guidance if isinstance(guidance, dict) else {}
    if not guidance.get("available") or guidance.get("coverage_complete") is False:
        return False
    covered = {str(key).split("#", maxsplit=1)[0] for key in (guidance.get("by_metric") or {})}
    covered |= {str(row.get("metric")) for row in guidance.get("commitments") or [] if isinstance(row, dict) and row.get("metric") and not row.get("abandoned")}
    if targets:
        return set(targets) <= covered
    return bool(guidance.get("by_metric"))


_REVISION_CUE_RE = re.compile(
    r"revis|rais|lower|updat|previous|prior guidance|up from|increas\w* guidance|guidance\w* increas|decreas\w* guidance",
    _I,
)
_OUTLOOK_CUE_RE = re.compile(r"expect|guidance|outlook|target|forecast|anticipat|projected", _I)
_ACTUAL_OR_OUTLOOK_CUE_RE = re.compile(
    r"expect|guidance|outlook|target|forecast|was|were|reached|ended|reported|grew|increased|declined|totaled|delivered|achieved|posted|recorded",
    _I,
)


def _det_ranges_by_metric(guidance: dict | None) -> tuple[set[str], dict[str, set[tuple[float, float]]]]:
    covered: set[str] = set()
    ranges: dict[str, set[tuple[float, float]]] = {}
    guidance = guidance if isinstance(guidance, dict) else {}
    covered |= {str(key).split("#", maxsplit=1)[0] for key in (guidance.get("by_metric") or {})}
    for row in guidance.get("commitments") or []:
        if not isinstance(row, dict) or not row.get("metric") or row.get("abandoned"):
            continue
        metric = str(row["metric"])
        covered.add(metric)
        for low_key, high_key in (("low", "high"), ("original_low", "original_high"), ("latest_low", "latest_high")):
            low, high = row.get(low_key), row.get(high_key)
            if isinstance(low, (int, float)) and isinstance(high, (int, float)):
                ranges.setdefault(metric, set()).add((round(float(low), 6), round(float(high), 6)))
    return covered, ranges


def _sentence_number_pairs(sentence: str) -> list[tuple[float, float]]:
    """Adjacent printed figure pairs normalised to ledger conventions (period years excluded)."""
    period_spans = [(start, end) for _label, start, end in _period_mentions(sentence)]
    numbers: list[float] = []
    for match in _NUMBER_RE.finditer(sentence):
        span = (match.start(), match.end())
        if any(span[0] < p_end and p_start < span[1] for p_start, p_end in period_spans) and re.fullmatch(r"20\d{2}", match.group(0).replace(",", "")):
            continue
        try:
            value = float(match.group(0).replace(",", ""))
        except ValueError:
            continue
        after = sentence[match.end() : match.end() + 16].lower()
        if "%" in after or "percent" in after:
            value = value / 100.0
        elif re.search(r"\b(billion|bn|b)\b", after):
            value = value * 1000.0
        numbers.append(value)
    return [
        (round(min(numbers[index], numbers[index + 1]), 6), round(max(numbers[index], numbers[index + 1]), 6))
        for index in range(len(numbers) - 1)
        if numbers[index] != numbers[index + 1]
    ]


def _primary_rows(evidence, subject_id, as_of) -> list[dict]:
    if subject_id or as_of:
        return primary_support_evidence(evidence, subject_id=subject_id, as_of=as_of)
    return [
        row
        for row in evidence or []
        if isinstance(row, dict) and str(row.get("kind") or "").strip().lower() in PRIMARY_EVIDENCE_KINDS and str(row.get("text") or "").strip()
    ]


def _unmatched_revision_cue(primary: list[dict], guidance: dict | None) -> bool:
    """True when primary text carries a numeric revision statement deterministically missed."""
    _covered, ranges = _det_ranges_by_metric(guidance)
    det_ranges = set().union(*ranges.values()) if ranges else set()
    for record in primary:
        text = str(record.get("text") or "")
        for start, end in _sentence_spans(text):
            sentence = text[start:end]
            if not _REVISION_CUE_RE.search(sentence):
                continue
            if any(pair[0] < pair[1] and pair not in det_ranges for pair in _sentence_number_pairs(sentence)):
                return True
    return False


def has_unmatched_revision_cue(evidence, guidance_state, *, subject_id=None, as_of=None) -> bool:
    """Whether acquired primary text states a revised range deterministic guidance missed.

    Production gate for the revised-guidance case: deterministic guidance may be
    ``available`` (original range found) yet a later primary statement revises it.
    Scans primary sentences for revision cues plus figure pairs absent from every
    deterministic commitment range (original/latest)."""
    return _unmatched_revision_cue(_primary_rows(evidence, subject_id, as_of), guidance_state if isinstance(guidance_state, dict) else {})


def _number_near_alias(sentence: str, alias: tuple[int, int], window: int) -> bool:
    period_spans = [(start, end) for _label, start, end in _period_mentions(sentence)]
    for match in _NUMBER_RE.finditer(sentence):
        span = (match.start(), match.end())
        if any(span[0] < p_end and p_start < span[1] for p_start, p_end in period_spans) and re.fullmatch(r"20\d{2}", match.group(0).replace(",", "")):
            continue
        if _span_distance(span, alias) <= window:
            return True
    return False


def derive_guidance_targets(evidence, guidance_state, *, subject_id=None, as_of=None) -> tuple[set[str], bool]:
    """Trustworthily derive guidance metrics worth extracting from acquired primary text.

    Deterministic scan (no model, no forecast): a metric is targeted when an
    outlook-cued primary sentence names it (vocabulary alias) with a nearby figure
    and either the metric has no deterministic commitment or the sentence revises
    a covered metric with a range pair absent from deterministic ranges. Returns
    ``(targets, unmatched_revision)``; empty targets mean extraction must not spend.
    """
    primary = _primary_rows(evidence, subject_id, as_of)
    covered, ranges = _det_ranges_by_metric(guidance_state if isinstance(guidance_state, dict) else {})
    targets: set[str] = set()
    unmatched = False
    for record in primary:
        text = str(record.get("text") or "")
        for start, end in _sentence_spans(text):
            sentence = text[start:end]
            if not _OUTLOOK_CUE_RE.search(sentence):
                continue
            pairs = _sentence_number_pairs(sentence)
            has_revision_cue = bool(_REVISION_CUE_RE.search(sentence))
            for metric in GUIDANCE_METRICS:
                alias = _alias_span(sentence, metric)
                if alias is None or not _number_near_alias(sentence, alias, window=100):
                    continue
                if metric not in covered:
                    targets.add(metric)
                elif has_revision_cue and any(pair[0] < pair[1] and pair not in ranges.get(metric, set()) for pair in pairs):
                    targets.add(metric)
                    unmatched = True
    return targets, unmatched


def derive_driver_targets(evidence, drivers_payload, *, subject_id=None, as_of=None) -> set[str]:
    """Trustworthily derive operating-driver kinds worth extracting from primary text.

    Deterministic scan: a kind is targeted when an actual/outlook-cued primary
    sentence names it (vocabulary alias) with a nearby figure and no validated or
    partial deterministic driver already covers that kind.
    """
    primary = _primary_rows(evidence, subject_id, as_of)
    payload = drivers_payload if isinstance(drivers_payload, dict) else {}
    covered = {
        str(row.get("kind"))
        for row in payload.get("drivers") or []
        if isinstance(row, dict) and row.get("status") in {"validated", "partial"} and row.get("kind")
    }
    targets: set[str] = set()
    for record in primary:
        text = str(record.get("text") or "")
        for start, end in _sentence_spans(text):
            sentence = text[start:end]
            if not _ACTUAL_OR_OUTLOOK_CUE_RE.search(sentence):
                continue
            for kind in DRIVER_KINDS:
                if kind in covered or kind in targets:
                    continue
                alias = _alias_span(sentence, kind)
                if alias is not None and _number_near_alias(sentence, alias, window=80):
                    targets.add(kind)
    return targets


def guidance_extraction_eligible(guidance_state, evidence, *, subject_id=None, as_of=None) -> bool:
    """Whether bounded guidance extraction is worth attempting for this state/evidence.

    True when deterministic guidance is unavailable but primary support exists, or
    when derived targets remain (uncovered outlook metrics in primary text, or an
    unmatched revision of a covered metric). Pure deterministic gate — the loop
    gap and budget/depth gates still apply downstream.
    """
    guidance = guidance_state if isinstance(guidance_state, dict) else {}
    primary = _primary_rows(evidence, subject_id, as_of)
    if not primary:
        return False
    if not guidance.get("available"):
        return True
    targets, _unmatched = derive_guidance_targets(primary, guidance, subject_id=subject_id, as_of=as_of)
    return bool(targets)


def _make_extraction_callback(extract, *, stage: str, subject_id, depth, allowed_depths, targets, max_facts):  # pylint: disable=too-many-return-statements
    allowed_depths = tuple(str(item).strip().lower() for item in allowed_depths or ())
    target_set = {str(item).strip().lower() for item in targets} if targets else None

    def _callback(gap, state, evidence, budget):  # pylint: disable=missing-function-docstring,too-many-return-statements
        state = state if isinstance(state, dict) else {}
        budget = budget if isinstance(budget, dict) else {}
        owner = str(subject_id).strip().lower() if subject_id else (str(state.get("company_id") or "").strip().lower() or None)
        provenance: dict = {
            "source": f"validated_{stage}_extraction",
            "stage": getattr(gap, "stage", stage),
            "depth": str(depth or ""),
            "allowed_depths": list(allowed_depths),
        }
        budget_depth = str(budget.get("depth") or "").strip().lower()
        if (depth and str(depth).strip().lower() not in allowed_depths) or (budget_depth and budget_depth not in allowed_depths):
            return _gate_result("provider_restriction", {**provenance, "gate": "depth_not_allowed"})
        remaining_cost = budget.get("remaining_cost_eur")
        if isinstance(remaining_cost, (int, float)) and not isinstance(remaining_cost, bool) and float(remaining_cost) <= 0:
            return _gate_result("budget_deferred", {**provenance, "gate": "remaining_cost_exhausted"})
        for key in ("remaining_actions", "remaining_gap_actions"):
            remaining = budget.get(key)
            if isinstance(remaining, (int, float)) and not isinstance(remaining, bool) and int(remaining) <= 0:
                return _gate_result("budget_deferred", {**provenance, "gate": f"{key}_exhausted"})
        as_of = budget.get("as_of") or state.get("as_of")
        primary = primary_support_evidence(evidence, subject_id=owner, as_of=as_of)
        if not primary:
            return _gate_result("insufficient_evidence", {**provenance, "gate": "no_primary_support"})
        # Trustworthy targets: explicit caller targets win; otherwise derive them
        # deterministically from the acquired primary text vs deterministic state
        # (uncovered outlook metrics / unmatched revisions / uncovered driver
        # kinds). No derived targets -> no spend, whatever the model might claim.
        effective_targets = target_set
        derived_unmatched = False
        if effective_targets is None:
            if stage == "guidance":
                guidance_state = state.get("guidance") if isinstance(state.get("guidance"), dict) else {}
                effective_targets, derived_unmatched = derive_guidance_targets(primary, guidance_state, subject_id=owner, as_of=as_of)
            else:
                payload_for_targets = state.get("operating_drivers") if isinstance(state.get("operating_drivers"), dict) else {}
                effective_targets = derive_driver_targets(primary, payload_for_targets, subject_id=owner, as_of=as_of)
            provenance["derived_targets"] = sorted(effective_targets)
            provenance["derived_unmatched_revision"] = derived_unmatched
            if not effective_targets:
                return _gate_result("insufficient_evidence", {**provenance, "gate": "no_unmatched_targets_in_primary"})
        if stage == "guidance":
            guidance_state = state.get("guidance") if isinstance(state.get("guidance"), dict) else {}
            if _guidance_coverage_complete(state, effective_targets) and not derived_unmatched and not _unmatched_revision_cue(primary, guidance_state):
                return _gate_result("insufficient_evidence", {**provenance, "gate": "deterministic_guidance_already_covers"})
        elif effective_targets:
            payload = state.get("operating_drivers") if isinstance(state.get("operating_drivers"), dict) else {}
            covered = {
                str(row.get("kind"))
                for row in payload.get("drivers") or []
                if isinstance(row, dict) and row.get("status") in {"validated", "partial"} and row.get("kind")
            }
            if effective_targets <= covered:
                return _gate_result("insufficient_evidence", {**provenance, "gate": "deterministic_drivers_already_cover"})
        envelope = support_envelope(primary)
        raw = extract(gap, state, envelope, budget)
        if not isinstance(raw, dict):
            return _gate_result("insufficient_evidence", {**provenance, "gate": "model_returned_non_dict"})
        requests = _as_int(raw.get("requests"))
        cost_eur = _as_float(raw.get("cost_eur"))
        if isinstance(remaining_cost, (int, float)) and not isinstance(remaining_cost, bool) and cost_eur > float(remaining_cost) + 1e-12:
            return {
                "candidate_facts": [],
                "requests": requests,
                "cost_eur": cost_eur,
                "limitation_kind": "budget_deferred",
                "provenance": {**provenance, "gate": "model_cost_exceeds_remaining_budget"},
            }
        candidates = raw.get("candidate_facts") or raw.get("facts") or raw.get("evidence") or []
        verify = verify_guidance_facts if stage == "guidance" else verify_driver_facts
        allowed = effective_targets
        valid, rejections = verify(candidates, registry_rows=primary, subject_id=owner, as_of=as_of, **({"allowed_metrics": allowed} if stage == "guidance" else {"allowed_kinds": allowed}))
        valid = valid[: max(0, int(max_facts))]
        result: dict = {
            "candidate_facts": valid,
            "requests": requests,
            "cost_eur": cost_eur,
            "provenance": {
                **provenance,
                "gate": "primary_support_window",
                "primary_evidence_ids": sorted({str(row.get("evidence_id")) for row in primary if row.get("evidence_id")}),
                "wrapper_rejections": rejections,
            },
        }
        if not valid and raw.get("limitation_kind"):
            # Preserve typed gates from the model callback (e.g. budget_deferred /
            # provider_quota from ai_disclosure_extractor) instead of collapsing
            # them to insufficient_evidence at the adapter.
            result["limitation_kind"] = raw.get("limitation_kind")
        return result

    return _callback


def make_guidance_extraction_callback(extract, *, subject_id=None, depth: str = "standard", allowed_depths=("standard", "deep"), target_metrics=None, max_facts: int = 4):
    """Wrap a model callback with depth/budget/primary-support gates + verification.

    The model callback receives only the narrow support envelope of subject-owned
    primary records; its candidate facts are independently verified before the
    validated-extraction adapter's own gate sees them. Zero spend (the model is
    never called) when depth is disallowed, budget is exhausted, no primary
    support was acquired, or deterministic guidance already covers the targets.
    """
    return _make_extraction_callback(extract, stage="guidance", subject_id=subject_id, depth=depth, allowed_depths=allowed_depths, targets=target_metrics, max_facts=max_facts)


def make_operating_driver_extraction_callback(extract, *, subject_id=None, depth: str = "standard", allowed_depths=("standard", "deep"), target_kinds=None, max_facts: int = 4):
    """Driver counterpart of :func:`make_guidance_extraction_callback`."""
    return _make_extraction_callback(extract, stage="driver", subject_id=subject_id, depth=depth, allowed_depths=allowed_depths, targets=target_kinds, max_facts=max_facts)


# --- model-facing callback (one capped, budget-preflighted call) -------------------------


def _exception_kind(exc: BaseException) -> str:
    """Map a model-call exception to a typed research-loop limitation kind (fail closed)."""
    name = type(exc).__name__
    lowered = name.casefold()
    message = str(exc).casefold()
    if "budget" in lowered or "budget" in message:
        return "budget_deferred"
    if name in {"AuthenticationError", "EntitlementError"} or "auth" in lowered:
        return "provider_restriction"
    if name == "QuotaExhaustedError" or "quota" in lowered or "429" in message or "rate limit" in message:
        return "provider_quota"
    if name == "OfflineViolation":
        return "insufficient_evidence"
    if name in {"ValidationError", "ModelValidationError", "CitationError"} or name.endswith("ValidationError"):
        return "insufficient_evidence"
    return "source_unavailable"


def _route_reserve_estimate(ai_client, role: str, system: str, user: str, max_output_tokens: int, override) -> tuple[float | None, str, dict]:
    """Route-aware cost-reserve estimate for one call, or ``(None, "unavailable", {})``.

    Mirrors ``chat_json`` routing (``resolve_ai_task_config`` against the client's
    baseline provider/model) and prices a conservative input-token upper bound plus
    the full output allowance with the configured price table. Never raises.
    """
    if override is not None:
        try:
            return float(override), "explicit", {}
        except (TypeError, ValueError):
            return None, "unavailable", {}
    provider = getattr(ai_client, "provider", None)
    model = getattr(ai_client, "model", None)
    if not provider or not model:
        return None, "unavailable", {}
    try:
        route = resolve_ai_task_config(role, str(provider), str(model), baseline_reasoning_effort=getattr(ai_client, "reasoning_effort", None))
        estimator = getattr(ai_client, "_estimate_input_tokens_upper", None)
        input_tokens = int(estimator(system, user)) if callable(estimator) else max(1, (len(system) + len(user)) // 3 + 64)
        usd = compute_cost_usd(route.model, input_tokens=input_tokens, output_tokens=max_output_tokens)
        return round(float(usd_to_eur(usd)), 6), "route_aware", {
            "provider": route.provider,
            "model": route.model,
            "matched_route": route.matched_route,
            "estimated_input_tokens": input_tokens,
        }
    except Exception:  # pylint: disable=broad-except
        return None, "unavailable", {}


def _scoped_call_records(ai_client, *, role: str, prompt_version_value: str, before_count: int) -> list[dict] | None:
    """This call's own usage records, filtered by role+prompt_version beyond the snapshot.

    A shared client under a parallel portfolio records other tickers' calls too;
    totals deltas would misattribute them. Matching on the deterministic
    per-invocation prompt_version (role|subject|stage|as_of) scopes the cost to
    this call even when interleaved. Returns None when the client exposes no
    usage summary.
    """
    usage_fn = getattr(ai_client, "usage_summary", None)
    if not callable(usage_fn):
        return None
    try:
        usage = usage_fn()
    except Exception:  # pylint: disable=broad-except
        return None
    if not isinstance(usage, dict):
        return None
    matching = [
        row
        for row in usage.get("call_records") or []
        if isinstance(row, dict) and row.get("role") == role and row.get("prompt_version") == prompt_version_value
    ]
    return matching[before_count:] if len(matching) >= before_count else matching[-1:] if matching else []


def ai_disclosure_extractor(
    ai_client,
    *,
    role: str,
    subject_id=None,
    max_input_chars: int = 12_000,
    max_output_tokens: int = 1_200,
    max_facts: int = 4,
    allowed_metrics=None,
    reserve_eur: float | None = None,
    prompt_version: str | None = None,
):
    """Model-facing extractor callback for :func:`make_guidance_extraction_callback` et al.

    Wiring (parent/orchestrator)::

        extract = ai_disclosure_extractor(ai_client, role="guidance_extraction", subject_id=owner)
        adapter = make_guidance_extraction_adapter(extract=extract, evidence_source=evidence,
                                                   subject_id=owner, currency=ccy, depth=depth)

    Exactly one capped call per invocation (no repair retry) through the shared
    ``call_chat_json`` wrapper with ``use_result_cache=result_cache_allowed_for``
    (offline clients never read/write the persistent result cache; warm HTTP
    replay remains): the envelope evidence is rendered into a bounded prompt
    (records carry the authoritative ``published_at`` stamp — top-level or
    metadata — plus exact currency/segment when the record states them; records
    dropped from the tail until under ``max_input_chars``; still oversized -> no
    call), a route-aware reserve estimate is preflighted against the loop budget's
    ``remaining_cost_eur`` (reserve above remaining -> ``budget_deferred`` at zero
    spend; the client's own budget guard remains as backstop), and the call is
    made with a deterministic per-invocation ``prompt_version``
    (``role|subject|stage|as_of``) plus a payload-shape ``validate`` so result-cache
    reuse is validated and point-in-time. Cost/requests are attributed from this
    call's own usage records (role+prompt_version scoped, safe under a shared
    client in a parallel portfolio), not from shared totals and not from
    model-returned numbers. Exceptions map to typed limitation kinds
    (:func:`_exception_kind`) with any billed scoped record still charged;
    malformed payloads degrade to zero facts with the scoped cost reported.
    Candidate facts themselves are verified downstream by the wrapper/projector —
    this callback trusts nothing the model returns beyond the fact list.
    """
    if not str(role or "").strip():
        raise ValueError("ai_disclosure_extractor requires a non-empty role")
    role = str(role).strip()
    system = (
        "You extract candidate facts from subject-owned primary-source excerpts for deterministic verification. "
        'Return ONLY JSON: {"candidate_facts": [...]} with at most '
        f"{max(1, int(max_facts))} facts. Each fact requires evidence_id, quote (an exact substring of that record's text), "
        "source_document, metric, period (a fiscal label such as FY2027 or Q32027), date (copy the record published_at exactly), "
        'scope, currency, unit, actual_vs_guidance ("actual" or "guidance"), accounting_basis '
        '("reported", "gaap", "adjusted", "non_gaap" or null), and value/low/high as PRINTED numbers in the quote '
        'with the printed unit (for example 10 with unit "pct" for 10%, and 55.5 with unit "bn" for $55.5 billion). '
        "Copy numbers, periods, currencies and basis markers exactly as stated; never compute, convert, annualise or "
        "infer a missing period or basis. Include only quotes that state the figure together with its period and "
        "basis; otherwise omit the fact. Return no other keys, no state updates and no recommendations."
    )

    def _validate_payload(payload) -> None:
        if not isinstance(payload, dict):
            raise ValueError("extraction payload must be a JSON object")
        facts = payload.get("candidate_facts", payload.get("facts"))
        if facts is not None and not isinstance(facts, list):
            raise ValueError("candidate_facts must be a list")

    def _extract(gap, state, evidence, budget):  # pylint: disable=too-many-locals
        state = state if isinstance(state, dict) else {}
        budget = budget if isinstance(budget, dict) else {}
        owner = str(subject_id).strip() if subject_id else str(state.get("company_id") or "").strip()
        as_of = _date_text(budget.get("as_of") or state.get("as_of"))
        stage_name = str(getattr(gap, "stage", "") or "")
        records: list[dict] = []
        for row in evidence or []:
            if not isinstance(row, dict) or not row.get("evidence_id") or not str(row.get("text") or "").strip():
                continue
            source_document = next((row[field] for field in ("source_document", "source_url", "url", "document_id") if row.get(field)), None)
            metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
            record_payload: dict = {
                "evidence_id": row.get("evidence_id"),
                "source_document": source_document,
                "kind": row.get("kind"),
                # Authoritative stamp (top-level or metadata) the verifier requires
                # the fact date to equal; without it the model could only guess.
                "published_at": _registry_stamp(row) or None,
                "text": str(row.get("text") or "")[:4000],
            }
            currency = _record_currency(row)
            if currency:
                record_payload["currency"] = currency
            segment_value = row.get("segment") or metadata.get("segment")
            if segment_value:
                record_payload["segment"] = segment_value
            records.append(record_payload)
        prompt_version_value = prompt_version or f"{role}_v1|subject:{owner}|stage:{stage_name}|as_of:{as_of}"
        provenance: dict = {
            "source": "ai_disclosure_extractor",
            "role": role,
            "prompt_version": prompt_version_value,
            "evidence_ids": [str(row["evidence_id"]) for row in records],
        }

        def _render(rows: list[dict]) -> str:
            return json.dumps(
                {
                    "subject_id": owner or None,
                    "stage": stage_name or None,
                    "as_of": as_of or None,
                    "allowed_metrics": sorted({str(item) for item in allowed_metrics}) if allowed_metrics else None,
                    "evidence": rows,
                },
                ensure_ascii=False,
                sort_keys=True,
            )

        user = _render(records)
        while records and len(system) + len(user) > max(0, int(max_input_chars)):
            records = records[:-1]
            user = _render(records)
        provenance["input_chars"] = len(system) + len(user)
        provenance["evidence_ids"] = [str(row["evidence_id"]) for row in records]
        if not records or len(system) + len(user) > max(0, int(max_input_chars)):
            return {
                "candidate_facts": [],
                "requests": 0,
                "cost_eur": 0.0,
                "limitation_kind": "insufficient_evidence",
                "provenance": {**provenance, "gate": "prompt_too_large_or_empty"},
            }
        reserve, reserve_source, reserve_detail = _route_reserve_estimate(ai_client, role, system, user, int(max_output_tokens), reserve_eur)
        remaining = budget.get("remaining_cost_eur")
        provenance.update({"reserve_eur": reserve, "reserve_source": reserve_source, **reserve_detail})
        if isinstance(remaining, (int, float)) and not isinstance(remaining, bool):
            provenance["remaining_cost_eur"] = float(remaining)
            if reserve is not None and reserve > float(remaining) + 1e-12:
                return {
                    "candidate_facts": [],
                    "requests": 0,
                    "cost_eur": 0.0,
                    "limitation_kind": "budget_deferred",
                    "provenance": {**provenance, "gate": "reserve_exceeds_remaining_budget"},
                }
        before = _scoped_call_records(ai_client, role=role, prompt_version_value=prompt_version_value, before_count=0)
        before_count = len(before) if before is not None else 0

        def _scoped_cost() -> tuple[int, float, str]:
            ours = _scoped_call_records(ai_client, role=role, prompt_version_value=prompt_version_value, before_count=before_count)
            if ours is None:
                return 1, float(reserve or 0.0), "reserve_estimate_fallback"
            return max(1, len(ours)), round(sum(_as_float(row.get("cost_eur")) for row in ours), 6), "scoped_call_records"

        try:
            from ..company.ai import call_chat_json, result_cache_allowed_for  # pylint: disable=import-outside-toplevel

            use_result_cache = result_cache_allowed_for(ai_client)
            provenance["use_result_cache"] = use_result_cache
            payload = call_chat_json(
                ai_client,
                role,
                system,
                user,
                max_output_tokens=int(max_output_tokens),
                prompt_version=prompt_version_value,
                validate=_validate_payload,
                use_result_cache=use_result_cache,
                point_in_time_cache=True,
                stage=stage_name or None,
                ticker=owner or None,
            )
        except Exception as exc:  # pylint: disable=broad-except
            requests, cost_eur, cost_source = _scoped_cost()
            if _exception_kind(exc) == "budget_deferred":
                requests, cost_eur = 0, 0.0
                cost_source = "pre_call_budget_guard"
            return {
                "candidate_facts": [],
                "requests": requests,
                "cost_eur": cost_eur,
                "limitation_kind": _exception_kind(exc),
                "provenance": {**provenance, "gate": "model_call_failed", "error_type": type(exc).__name__, "cost_source": cost_source},
            }
        requests, cost_eur, cost_source = _scoped_cost()
        if not isinstance(payload, dict):
            return {
                "candidate_facts": [],
                "requests": requests,
                "cost_eur": cost_eur,
                "limitation_kind": "insufficient_evidence",
                "provenance": {**provenance, "gate": "model_returned_non_dict", "cost_source": cost_source},
            }
        facts = payload.get("candidate_facts", payload.get("facts"))
        if not isinstance(facts, list):
            facts = []
        ignored_keys = sorted(str(key) for key in payload if key not in {"candidate_facts", "facts"})
        return {
            "candidate_facts": facts,
            "requests": requests,
            "cost_eur": cost_eur,
            "provenance": {**provenance, "cost_source": cost_source, "ignored_model_keys": ignored_keys},
        }

    return _extract


# --- guidance projection through the ledger validator --------------------------------------


def _stored_guidance_value(printed, unit: str, *, is_percent: bool) -> tuple[float, str]:
    value = float(printed)
    u = str(unit or "").strip().casefold()
    if is_percent or u in _PCT_LIKE_UNITS:
        return (value / 100.0 if is_percent else value), "pct"
    if u in _SCALE_TO_MILLIONS:
        return value * _SCALE_TO_MILLIONS[u], "m"
    if u.endswith("_m"):
        return value, "m"
    return value, u or "m"


def _raw_commitment_from_fact(fact: dict) -> dict:
    metric = str(fact.get("metric") or "")
    period = str(fact.get("period") or "")
    unit = str(fact.get("unit") or "")
    is_percent = bool(fact.get("is_percent_value"))
    bound = fact.get("bound") if fact.get("bound") in {"min", "max"} else None
    low_raw, high_raw, value_raw = fact.get("low"), fact.get("high"), fact.get("value", fact.get("amount"))
    if bound == "min":
        low, stored_unit = _stored_guidance_value(low_raw if low_raw is not None else value_raw, unit, is_percent=is_percent)
        high = None
    elif bound == "max":
        high, stored_unit = _stored_guidance_value(high_raw if high_raw is not None else value_raw, unit, is_percent=is_percent)
        low = None
    elif low_raw is not None or high_raw is not None:
        low = _stored_guidance_value(low_raw, unit, is_percent=is_percent)[0] if low_raw is not None else None
        high, stored_unit = _stored_guidance_value(high_raw if high_raw is not None else value_raw, unit, is_percent=is_percent)
        if low_raw is not None:
            stored_unit = _stored_guidance_value(low_raw, unit, is_percent=is_percent)[1]
    else:
        low, stored_unit = _stored_guidance_value(value_raw, unit, is_percent=is_percent)
        high = low
    change_type = "growth_reported" if metric.endswith("_growth") else "level"
    accounting = fact.get("accounting_basis") if fact.get("accounting_basis") in {"reported", "non_gaap"} else None
    basis_value = fact.get("basis")
    basis = "fx_neutral" if basis_value == "fx_neutral" else ("yoy" if change_type == "growth_reported" else (basis_value or "reported"))
    segment = fact.get("segment")
    sign_source = low if low is not None else high
    sign = "negative" if sign_source is not None and float(sign_source) < 0 else "positive" if sign_source else "zero"
    quote = str(fact.get("quote") or "")
    parts = [metric, period]
    if accounting:
        parts.append(accounting)
    if basis == "fx_neutral" and change_type == "level":
        parts.append("fx_neutral")
    if segment:
        parts.append(re.sub(r"[^a-z0-9]+", "_", str(segment).lower()).strip("_"))
    prior_low = prior_high = None
    if fact.get("prior_low") is not None:
        prior_low = _stored_guidance_value(fact.get("prior_low"), unit, is_percent=is_percent)[0]
    if fact.get("prior_high") is not None:
        prior_high = _stored_guidance_value(fact.get("prior_high"), unit, is_percent=is_percent)[0]
    return {
        "commitment_id": ":".join(parts),
        "metric": metric,
        "segment": segment,
        "period": period,
        "basis": basis,
        "accounting_basis": accounting,
        "currency": fact.get("currency") if metric not in GUIDANCE_COUNT_METRICS else None,
        "change_type": change_type,
        "sign": sign,
        "comparison_reference": None,
        "reference_metric": metric.removesuffix("_growth"),
        "revision_cue": "ai_extraction_revision" if fact.get("is_revision") else None,
        "role": "one_sided_bound" if bound else "management_expectation",
        "source_excerpt": quote,
        "representative": "management",
        "published": fact.get("date"),
        "original": {
            "low": low,
            "high": high,
            "definition": metric,
            "unit": stored_unit,
            "deadline": None,
            "bound": bound,
            "directional": bool(bound),
            "change_type": change_type,
            "sign": sign,
            "comparison_reference": None,
            "reference_metric": metric.removesuffix("_growth"),
            "role": "one_sided_bound" if bound else "management_expectation",
        },
        "bound": bound,
        "directional": bool(bound),
        "revisions": [],
        "actual": None,
        "actual_period": period,
        "actual_definition": metric,
        "external_shock": False,
        "explanation": None,
        "definition_changed": False,
        "abandoned": False,
        "deadline_met": None,
        "evidence": [
            {
                "evidence_id": fact.get("evidence_id"),
                "source_url": fact.get("source_url") or fact.get("url"),
                "company_id": fact.get("scope"),
                "quote": quote[:280],
                "published_at": fact.get("date"),
            }
        ],
        "_ai_extraction": {
            "is_revision": bool(fact.get("is_revision")),
            "prior_low": prior_low,
            "prior_high": prior_high,
            "evidence_ids": [fact.get("evidence_id")] if fact.get("evidence_id") else [],
        },
    }


def _raw_commitment_from_flattened(item: dict) -> dict:
    """Reconstruct a raw ledger commitment from a flattened structured-guidance row."""
    metric = item.get("metric")
    evidence_rows = [
        {"evidence_id": eid, "quote": item.get("source_excerpt"), "published_at": item.get("published")}
        for eid in item.get("source_evidence_ids") or []
        if eid
    ]
    return {
        "commitment_id": item.get("commitment_id") or f"{metric}:{item.get('period')}",
        "metric": metric,
        "segment": item.get("segment"),
        "period": item.get("period"),
        "basis": item.get("basis"),
        "accounting_basis": item.get("accounting_basis"),
        "currency": item.get("currency"),
        "change_type": item.get("change_type"),
        "sign": item.get("sign"),
        "comparison_reference": item.get("comparison_reference"),
        "reference_metric": item.get("reference_metric"),
        "revision_cue": item.get("revision_cue"),
        "role": item.get("role"),
        "source_excerpt": item.get("source_excerpt"),
        "representative": "management",
        "published": item.get("published"),
        "original": {
            "low": item.get("original_low"),
            "high": item.get("original_high"),
            "definition": metric,
            "unit": item.get("unit"),
            "deadline": None,
            "bound": item.get("bound"),
            "directional": bool(item.get("directional")),
            "change_type": item.get("change_type"),
            "sign": item.get("sign"),
            "comparison_reference": item.get("comparison_reference"),
            "reference_metric": item.get("reference_metric"),
            "role": item.get("role"),
        },
        "bound": item.get("bound"),
        "directional": bool(item.get("directional")),
        "revisions": copy.deepcopy(item.get("revisions") or []),
        "actual": item.get("actual"),
        "actual_period": item.get("actual_period"),
        "actual_definition": metric,
        "external_shock": bool(item.get("external_shock")),
        "explanation": None,
        "definition_changed": bool(item.get("definition_changed")),
        "abandoned": bool(item.get("abandoned")),
        "superseded_by_actual": bool(item.get("superseded_by_actual")),
        "deadline_met": None,
        "evidence": evidence_rows,
    }


def _raw_commitment_key(raw: dict) -> tuple:
    accounting = _normalise_accounting_basis(raw.get("accounting_basis")) or "reported"
    fx = "fx_neutral" if str(raw.get("basis") or "").strip().lower() == "fx_neutral" else "reported"
    return (raw.get("metric"), raw.get("period"), raw.get("change_type"), accounting, fx, str(raw.get("segment") or ""))


def _latest_range(raw: dict) -> tuple:
    original = raw.get("original") or {}
    low, high, bound = original.get("low"), original.get("high"), raw.get("bound") or original.get("bound")
    latest_date = str(raw.get("published") or "")
    for revision in raw.get("revisions") or []:
        if revision.get("low") is not None or revision.get("high") is not None:
            if revision.get("low") is not None:
                low = revision.get("low")
            if revision.get("high") is not None:
                high = revision.get("high")
            bound = revision.get("bound", bound)
            latest_date = str(revision.get("date") or latest_date)
    return low, high, bound, latest_date


def _apply_extracted_commitments(existing_raw: list[dict], extracted_raws: list[dict]) -> tuple[list[dict], list[dict], list[dict], list[str]]:
    """Merge extracted raw commitments into deterministic ones (revisions append, conflicts preserve)."""
    merged = copy.deepcopy(existing_raw)
    index = {_raw_commitment_key(raw): raw for raw in merged}
    applied: list[dict] = []
    conflicts: list[dict] = []
    limitations: list[str] = []
    for raw in extracted_raws:
        candidate = copy.deepcopy(raw)
        meta = candidate.pop("_ai_extraction", None) if isinstance(candidate.get("_ai_extraction"), dict) else {}
        key = _raw_commitment_key(candidate)
        match = index.get(key)
        original = candidate.get("original") or {}
        new_range = (original.get("low"), original.get("high"), candidate.get("bound") or original.get("bound"))
        if match is None:
            merged.append(candidate)
            index[key] = candidate
            applied.append(raw)
            continue
        det_low, det_high, det_bound, det_date = _latest_range(match)
        if new_range == (det_low, det_high, det_bound):
            limitations.append(
                f"bounded AI extraction corroborated deterministic guidance for {candidate.get('metric')} {candidate.get('period')} with the same range; the deterministic row is preserved unchanged"
            )
            continue
        prior_low, prior_high = meta.get("prior_low"), meta.get("prior_high")
        prior_ok = (prior_low is None and prior_high is None) or (prior_low == det_low and prior_high == det_high)
        published = str(candidate.get("published") or "")
        if meta.get("is_revision") and prior_ok and (not det_date or published >= det_date):
            revision = {
                "date": candidate.get("published"),
                "low": original.get("low"),
                "high": original.get("high"),
                "bound": candidate.get("bound") or original.get("bound"),
                "directional": bool(candidate.get("directional")),
                "excerpt": str(candidate.get("source_excerpt") or "")[:240],
            }
            revisions = match.setdefault("revisions", [])
            if not any(r.get("date") == revision["date"] and r.get("low") == revision["low"] and r.get("high") == revision["high"] for r in revisions):
                revisions.append(revision)
            applied.append(raw)
            continue
        conflicts.append(
            {
                "metric": candidate.get("metric"),
                "period": candidate.get("period"),
                "segment": candidate.get("segment"),
                "deterministic": {"low": det_low, "high": det_high, "bound": det_bound, "latest_date": det_date or None},
                "extracted": {"low": new_range[0], "high": new_range[1], "bound": new_range[2], "published": candidate.get("published"), "is_revision": bool(meta.get("is_revision"))},
                "reason": "extracted_range_conflicts_with_deterministic_guidance_preserved",
            }
        )
        limitations.append(
            f"bounded AI extraction conflict for {candidate.get('metric')} {candidate.get('period')}: extracted range [{new_range[0]}, {new_range[1]}] "
            f"conflicts with deterministic guidance [{det_low}, {det_high}]; the deterministic row is preserved and no revision is recorded"
        )
    return merged, applied, conflicts, limitations


def _resolve_as_of(state: dict, facts: list[dict], explicit=None) -> str:
    if explicit:
        return _date_text(explicit)
    if isinstance(state, dict):
        if state.get("as_of"):
            return _date_text(state.get("as_of"))
        for key in ("guidance", "operating_drivers"):
            section = state.get(key) if isinstance(state.get(key), dict) else {}
            provenance = section.get("provenance") if isinstance(section, dict) else {}
            if isinstance(provenance, dict) and provenance.get("as_of"):
                return _date_text(provenance.get("as_of"))
    dates = sorted({_date_text(fact.get("date")) for fact in facts if isinstance(fact, dict) and _date_text(fact.get("date"))})
    return dates[-1] if dates else ""


def _rebuild_structured(raw_commitments, *, analysis_evidence, financial_package, as_of, currency, subject_id, build_guidance):
    build_fn = build_guidance
    if build_fn is None:
        from .guidance import build_structured_guidance as build_fn  # pylint: disable=import-outside-toplevel
    return build_fn(
        {"evidence": list(analysis_evidence or []), "financial_package": financial_package or {}},
        as_of=str(as_of),
        currency=currency,
        commitments=raw_commitments,
        subject_id=subject_id,
    )


def _annotate_ai_commitments(structured: dict, applied_raws: list[dict]) -> None:
    if not applied_raws or not isinstance(structured, dict):
        return
    applied_keys = set()
    for raw in applied_raws:
        original = raw.get("original") or {}
        applied_keys.add((_raw_commitment_key(raw), original.get("low"), original.get("high")))
    for commitment in structured.get("commitments") or []:
        if not isinstance(commitment, dict):
            continue
        key = _raw_commitment_key(
            {
                "metric": commitment.get("metric"),
                "period": commitment.get("period"),
                "change_type": commitment.get("change_type"),
                "accounting_basis": commitment.get("accounting_basis"),
                "basis": commitment.get("basis"),
                "segment": commitment.get("segment"),
            }
        )
        if (key, commitment.get("low"), commitment.get("high")) in applied_keys:
            commitment["extraction_source"] = "validated_ai_extraction"
            commitment["forecast_adoption"] = False
            commitment["comparator_only"] = True


def project_guidance_facts(facts, state, gap, *, registry_rows=None, as_of=None, currency=None, financial_package=None, build_guidance=None, subject_id=None) -> dict:
    """Trusted projector: verified guidance facts -> merged structured guidance + extraction payload.

    Re-verifies every fact against the quote (and registry when supplied), converts
    printed numbers to ledger conventions and merges through
    :func:`build_structured_guidance` (existing ledger validator): new keys append
    commitments, evidenced revisions append to the deterministic commitment with
    the original preserved, duplicates corroborate, and conflicts preserve the
    deterministic row. Returns ``{}`` when no fact survives re-verification.
    """
    del gap
    state = state if isinstance(state, dict) else {}
    owner = str(subject_id).strip().lower() if subject_id else (str(state.get("company_id") or "").strip().lower() or None)
    resolved_as_of = _resolve_as_of(state, list(facts or []), explicit=as_of)
    valid, rejections = _verify_facts(facts, registry_rows=registry_rows, subject_id=owner, as_of=resolved_as_of, stage="guidance")
    if not valid:
        return {}
    existing = state.get("guidance") if isinstance(state.get("guidance"), dict) else {}
    raw_existing = [_raw_commitment_from_flattened(item) for item in existing.get("commitments") or [] if isinstance(item, dict)]
    extracted_raws = [_raw_commitment_from_fact(fact) for fact in valid]
    merged_raw, applied, conflicts, merge_limitations = _apply_extracted_commitments(raw_existing, extracted_raws)
    existing_currency = currency or ((existing.get("provenance") or {}).get("currency") if isinstance(existing.get("provenance"), dict) else None)
    evidence_rows = [row for row in registry_rows or [] if isinstance(row, dict)]
    if applied or conflicts:
        structured = _rebuild_structured(
            merged_raw,
            analysis_evidence=evidence_rows,
            financial_package=financial_package,
            as_of=resolved_as_of,
            currency=existing_currency,
            subject_id=owner,
            build_guidance=build_guidance,
        )
        _annotate_ai_commitments(structured, applied)
        structured["limitations"] = list(dict.fromkeys([*(structured.get("limitations") or []), *merge_limitations]))
        structured["provenance"] = {
            **(structured.get("provenance") or {}),
            "ai_extraction": {
                "source": "validated_ai_extraction",
                "fact_count": len(valid),
                "applied_count": len(applied),
                "conflict_count": len(conflicts),
                "evidence_ids": sorted({str(fact.get("evidence_id")) for fact in valid if fact.get("evidence_id")}),
                "forecast_adoption": False,
                "comparator_only": True,
            },
        }
    else:
        structured = copy.deepcopy(existing)
    payload = {
        "available": bool(applied),
        "commitments": copy.deepcopy(applied),
        "facts": copy.deepcopy(valid),
        "conflicts": conflicts,
        "rejections": rejections,
        "limitations": list(dict.fromkeys([*merge_limitations, "bounded AI extraction rows are comparator evidence only and are not adopted as forecast assumptions"])),
        "forecast_adoption": False,
        "comparator_only": True,
        "provenance": {
            "source": "validated_ai_extraction",
            "fact_count": len(valid),
            "applied_count": len(applied),
            "conflict_count": len(conflicts),
            "evidence_ids": sorted({str(fact.get("evidence_id")) for fact in valid if fact.get("evidence_id")}),
        },
    }
    updates: dict = {"guidance_extraction": payload}
    if applied or conflicts:
        updates["guidance"] = structured
    return updates


def rebuild_guidance_with_extracted_commitments(  # pylint: disable=too-many-arguments
    deterministic_guidance, extraction_payload, *, as_of, currency=None, financial_package=None, build_guidance=None, subject_id=None, evidence_rows=None
) -> dict:
    """Comparator-only structured guidance: deterministic rows + verified extracted commitments.

    For post-loop display/comparison after the orchestrator rebuilds deterministic
    guidance: the extracted raw commitments (``state["guidance_extraction"]``) are
    merged through the same ledger validator and stamped comparator-only. Never
    feed the result to forecast hints or adoption logic.
    """
    deterministic_guidance = deterministic_guidance if isinstance(deterministic_guidance, dict) else {}
    payload = extraction_payload if isinstance(extraction_payload, dict) else {}
    raw_existing = [_raw_commitment_from_flattened(item) for item in deterministic_guidance.get("commitments") or [] if isinstance(item, dict)]
    extracted_raws = [row for row in payload.get("commitments") or [] if isinstance(row, dict)]
    merged_raw, applied, conflicts, merge_limitations = _apply_extracted_commitments(raw_existing, extracted_raws)
    resolved_currency = currency or ((deterministic_guidance.get("provenance") or {}).get("currency") if isinstance(deterministic_guidance.get("provenance"), dict) else None)
    structured = _rebuild_structured(
        merged_raw,
        analysis_evidence=list(evidence_rows or []),
        financial_package=financial_package,
        as_of=_date_text(as_of),
        currency=resolved_currency,
        subject_id=subject_id,
        build_guidance=build_guidance,
    )
    _annotate_ai_commitments(structured, applied)
    structured["limitations"] = list(
        dict.fromkeys(
            [
                *(structured.get("limitations") or []),
                *merge_limitations,
                "comparator-only: guidance rows from validated AI extraction are shown for comparison and are not adopted as forecast assumptions",
            ]
        )
    )
    structured["provenance"] = {
        **(structured.get("provenance") or {}),
        "ai_extraction": {
            "source": "validated_ai_extraction",
            "applied_count": len(applied),
            "conflict_count": len(conflicts),
            "evidence_ids": sorted({str(eid) for row in applied for eid in ((row.get("_ai_extraction") or {}).get("evidence_ids") or []) if eid}),
            "forecast_adoption": False,
            "comparator_only": True,
        },
    }
    structured["guidance_extraction"] = {**copy.deepcopy(payload), "forecast_adoption": False, "comparator_only": True}
    return structured


# --- driver projection through the operating-driver validator ------------------------------


def project_operating_driver_facts(facts, state, gap, *, classification=None, segment_financials=None, evidence_by_id=None, registry_rows=None, as_of=None, subject_id=None) -> dict:
    """Trusted projector: verified driver facts -> merged drivers payload + extraction payload.

    Facts are re-verified, then merged by
    :func:`merge_extracted_driver_facts` (existing candidate validator over exact
    quotes): deterministic rows are preserved, corroborations merge evidence ids,
    conflicts are refused without overwriting, and new validated/partial rows are
    stamped comparator-only. Returns ``{}`` when no fact survives re-verification.
    """
    del gap
    state = state if isinstance(state, dict) else {}
    owner = str(subject_id).strip().lower() if subject_id else (str(state.get("company_id") or "").strip().lower() or None)
    resolved_as_of = _resolve_as_of(state, list(facts or []), explicit=as_of)
    valid, rejections = _verify_facts(facts, registry_rows=registry_rows, subject_id=owner, as_of=resolved_as_of, stage="driver")
    if not valid:
        return {}
    by_id: dict[str, dict] = {}
    for row in registry_rows or []:
        if isinstance(row, dict) and row.get("evidence_id"):
            by_id[str(row["evidence_id"])] = row
    for key, row in (evidence_by_id or {}).items():
        if isinstance(row, dict):
            by_id[str(key)] = row
    existing = state.get("operating_drivers") if isinstance(state.get("operating_drivers"), dict) else {}
    merged = merge_extracted_driver_facts(
        existing,
        valid,
        classification=classification if classification is not None else (state.get("classification") or {}),
        segment_financials=segment_financials if segment_financials is not None else {},
        evidence_by_id=by_id,
        as_of=resolved_as_of,
        subject_id=owner,
    )
    new_rows = [row for row in merged.get("drivers") or [] if row.get("extraction_source") == "validated_ai_extraction"]
    conflicts = [row for row in merged.get("refusals") or [] if str(row.get("reason") or "").startswith("ai_extraction")]
    if any(row.get("status") in {"validated", "partial"} for row in new_rows):
        merged["status"] = "resolved"
    payload = {
        "available": bool(valid),
        "facts": copy.deepcopy(valid),
        "drivers": copy.deepcopy(new_rows),
        "conflicts": conflicts,
        "rejections": rejections,
        "limitations": ["bounded AI extraction driver rows are comparator evidence only and are not adopted as forecast inputs"],
        "forecast_adoption": False,
        "comparator_only": True,
        "provenance": {
            "source": "validated_ai_extraction",
            "fact_count": len(valid),
            "new_driver_count": len(new_rows),
            "conflict_count": len(conflicts),
            "evidence_ids": sorted({str(fact.get("evidence_id")) for fact in valid if fact.get("evidence_id")}),
        },
    }
    return {"operating_drivers": merged, "operating_driver_extraction": payload}
