"""Shared contracts for the Milestone 7.6 daily briefing.

Every briefing component (state, calendar, snapshot, change detection, environment,
company/portfolio intelligence, rendering and the orchestrator) reads and writes the
same JSON-serializable shapes defined here. Keeping the contract in one small module
prevents parallel implementations of schemas, status vocabularies and privacy rules.

The full report shape produced by :func:`invest.briefing.orchestrator.run_briefing` is::

    {
      "schema": "m7_6_daily_briefing_v1",
      "briefing_id": "...",
      "content_fingerprint": "...",
      "generated_at_utc": "...",
      "as_of": "...",                     # analytical cutoff
      "information_cutoff": "...",        # latest evidence timestamp considered
      "session": {...},                   # calendar/timezone/market state
      "mode": {...},                      # offline/refresh/depth/budget/plan_only
      "baseline": {...},                  # first briefing vs comparison baseline
      "portfolio": {...},                 # snapshot identity, age, reconciliation, exposures
      "environment": {...},               # macro/sector/volatility/events/transmission
      "developments": [...],              # prioritized, deduplicated, explainable changes
      "theses": [...],                    # thesis evolution per issuer
      "valuation_attribution": [...],     # price vs fundamental value attribution
      "risk": {...},                      # risk changes, stress, unquantifiable exposures
      "opportunities": [...],             # evidence-supported existing/watchlist ideas
      "decisions": {...},                 # decision support with explicit withheld states
      "upcoming_events": {...},           # next 24h / 7d / 30d monitoring calendar
      "research_priorities": [...],       # specific, bounded next investigations
      "data_freshness": {...},            # freshness and missing evidence summary
      "missing_information": [...],       # unresolved evidence gaps
      "limitations": [...],               # methodological and operational limits
      "metrics": {...},                   # elapsed/provider/AI/cost/recompute accounting
      "state": {...}                      # persistence and comparison identity
    }

No component may invent values, probabilities, dates or sensitivities. Missing
evidence is represented with explicit ``unavailable`` / ``insufficient_evidence``
states and reasons, never as zero or neutral.
"""

from __future__ import annotations

import hashlib
import json
import math
from datetime import UTC, date, datetime
from typing import Any

BRIEFING_SCHEMA = "m7_6_daily_briefing_v1"
STATE_SCHEMA = "m7_6_briefing_state_v1"
DEVELOPMENT_SCHEMA = "m7_6_briefing_development_v1"
SNAPSHOT_SCHEMA = "m7_6_portfolio_snapshot_v1"
DEFAULT_TIMEZONE = "Europe/Luxembourg"
DEFAULT_REPORT_DIR = ".cache/reports/briefing"

ATTENTION_LEVELS = ("critical", "high", "medium", "informational")
ATTENTION_RANK = {level: rank for rank, level in enumerate(ATTENTION_LEVELS)}

CHANGE_STATUSES = (
    "newly_observed",
    "newly_published",
    "newly_verified",
    "revised",
    "improved",
    "deteriorated",
    "resolved",
    "superseded",
    "persistent",
    "unchanged",
    "unavailable",
    "recovered",
)

THESIS_STATES = (
    "strengthened",
    "unchanged",
    "under_pressure",
    "weakened",
    "invalidated",
    "insufficient_evidence",
)
THESIS_STATE_ALIASES = {
    "intact": "unchanged",
    "partially_invalidated": "weakened",
    "invalidated": "invalidated",
    "under_pressure": "under_pressure",
    "strengthened": "strengthened",
    "insufficient_evidence": "insufficient_evidence",
}

EVIDENCE_BASES = (
    "verified_numeric",
    "evidence_based_estimated",
    "conditional_scenario",
    "explicit_assumption",
    "qualitative_only",
    "unresolved_applicability",
)

DECISION_STATES = (
    "maintain_current_positions",
    "investigate_increase",
    "investigate_reduction",
    "review_deteriorating_position",
    "preserve_liquidity",
    "deploy_contribution",
    "rebalance_concentration",
    "await_information",
    "no_change_justified",
    "no_implementable_improvement",
    "inadequate_research",
    "infeasible_mandate",
    "manual_review_required",
)

MARKET_STATES = (
    "weekend",
    "holiday",
    "pre_market",
    "regular_hours",
    "after_hours",
    "closed",
)

SESSIONS = ("morning", "pre-us", "close", "intraday", "auto")

# Component identifiers used in selective invalidation and metrics accounting.
COMPONENT_IDS = (
    "portfolio_snapshot",
    "portfolio_accounting",
    "portfolio_risk",
    "macro_conditions",
    "sector_conditions",
    "event_registry",
    "company_research",
    "red_flags",
    "thesis_monitoring",
    "valuation",
    "expected_returns",
    "valuation_attribution",
    "opportunities",
    "decisions",
    "upcoming_events",
    "research_priorities",
    "briefing_render",
)

# Relative weights are public-safe; absolute portfolio amounts stay in private reports.
ROUNDING = {
    "weight": 6,
    "percent": 6,
    "price": 6,
    "value": 2,
    "score": 6,
    "cost_eur": 6,
}


def utc_now() -> datetime:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(UTC)


def utc_now_iso() -> str:
    """Return the current UTC timestamp in compact ISO-8601 form."""
    return utc_now().isoformat().replace("+00:00", "Z")


def iso_utc(value: datetime | None) -> str | None:
    """Format a datetime as UTC ISO-8601, or return ``None``."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def parse_datetime(value: Any, *, default_tz=UTC) -> datetime | None:
    """Parse a date/timestamp string into a timezone-aware datetime.

    Date-only values are interpreted as midnight in ``default_tz`` (not UTC) so an
    analytical date such as ``2026-12-27`` aligns with the investor's local day.
    Returns ``None`` for empty or malformed input instead of raising.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=default_tz)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=default_tz)
    text = str(value).strip()
    if not text:
        return None
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    if "t" in text:
        text = text.replace("t", "T", 1)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        try:
            parsed = datetime.fromisoformat(text[:10])
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=default_tz)
    return parsed


def date_text(value: Any) -> str | None:
    """Return the ISO date prefix (``YYYY-MM-DD``) of a value when available."""
    parsed = parse_datetime(value)
    return parsed.date().isoformat() if parsed else (str(value)[:10] if value else None)


def canonical_json(payload: Any) -> str:
    """Serialize a payload as deterministic compact JSON."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)


def sha256_json(payload: Any) -> str:
    """Return a deterministic SHA-256 hex digest of a JSON-serializable payload."""
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def short_hash(value: Any, length: int = 16) -> str:
    """Return a short stable digest used for development and briefing identifiers."""
    return sha256_json(value)[:length]


def round_or_none(value: Any, digits: int = 6) -> float | None:
    """Coerce a finite number and round it; booleans and non-finite values return ``None``."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return round(number, digits)


def as_dict(value: Any) -> dict:
    """Return ``value`` when it is a dict, else an empty dict."""
    return value if isinstance(value, dict) else {}


def as_list(value: Any) -> list:
    """Return ``value`` when it is a list, else an empty list."""
    return value if isinstance(value, list) else []


def record_rows(value: Any) -> list[dict]:
    """Return the dict rows of a list value, else an empty list."""
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def bounded_text(value: Any, *, limit: int = 400) -> str | None:
    """Return a bounded stripped string, or ``None`` for empty input."""
    if value is None:
        return None
    text = str(value).strip()
    return text[:limit] if text else None


def rounded_number(value: Any, digits: int = 10) -> float | None:
    """Coerce a finite non-boolean number rounded to ``digits``, else ``None``."""
    return round_or_none(value, digits)


def relative_change(current: float | None, previous: float | None) -> float | None:
    """Return fractional change, or ``None`` when either side is unavailable."""
    if current is None or previous is None or previous == 0:
        return None
    return round_or_none(current / previous - 1.0, 6)


def as_of_text(value: Any, *, limit: int = 30) -> str | None:
    """Return ISO date text for an as_of supplied as datetime/date/str."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()[:limit]
    return bounded_text(value, limit=limit)


def compact_value(value: Any, *, depth: int = 0, limit: int = 12, dict_limit: int = 24, text_limit: int = 400) -> Any:  # pylint: disable=too-many-arguments
    """Bound a value for JSON-safe compact summaries (depth/list/dict/text caps)."""
    if isinstance(value, str):
        return value[:text_limit]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if depth >= 3:
        return "..." if value else value
    if isinstance(value, list):
        return [compact_value(item, depth=depth + 1, limit=limit, dict_limit=dict_limit, text_limit=text_limit) for item in value[:limit]]
    if isinstance(value, dict):
        return {str(k): compact_value(v, depth=depth + 1, limit=limit, dict_limit=dict_limit, text_limit=text_limit) for k, v in list(value.items())[:dict_limit]}
    return str(value)[:text_limit]


def first_present(mapping: dict | None, *keys: str, default=None):
    """Return the first non-None value among ``keys`` in ``mapping``."""
    mapping = mapping if isinstance(mapping, dict) else {}
    for key in keys:
        value = mapping.get(key)
        if value is not None:
            return value
    return default


def limited(items: Any, limit: int = 10) -> list:
    """Return at most ``limit`` items from a list-like value."""
    if not isinstance(items, list):
        return []
    return items[: max(0, int(limit))]


def make_development(  # pylint: disable=too-many-arguments
    *,
    category: str,
    title: str,
    what_happened: str,
    status: str = "newly_observed",
    priority: str = "informational",
    issuer_id: str | None = None,
    ticker: str | None = None,
    issuer_name: str | None = None,
    available_at: str | None = None,
    observed_at: str | None = None,
    source: dict | None = None,
    previous_expectation: str | None = None,
    what_changed: str | None = None,
    financial_significance: str | None = None,
    thesis_implication: str | None = None,
    confidence: str = "low",
    uncertainty: str | None = None,
    monitor_next: list | None = None,
    dedup_group: str | None = None,
    evidence_basis: str = "qualitative_only",
    transmission: dict | list | None = None,
    portfolio_exposure: dict | None = None,
    materiality: dict | None = None,
    subcategory: str | None = None,
    event_id: str | None = None,
    source_ids: list | None = None,
    payload: dict | None = None,
) -> dict:
    """Construct one development record with the shared schema and stable identity.

    The ``development_id`` is content-addressed from the event/category/issuer and the
    normalized factual core (not timestamps), so repeating the same observation with
    a new run timestamp produces the same identity and cannot be announced twice.
    """
    identity_payload = {
        "category": str(category),
        "subcategory": subcategory,
        "issuer_id": issuer_id,
        "event_id": event_id,
        "dedup_group": dedup_group,
        "title": str(title)[:240],
        "what_happened": str(what_happened)[:500],
    }
    return {
        "schema": DEVELOPMENT_SCHEMA,
        "development_id": f"DEV_{short_hash(identity_payload, 20)}",
        "category": str(category),
        "subcategory": subcategory,
        "title": str(title),
        "priority": priority if priority in ATTENTION_LEVELS else "informational",
        "status": status if status in CHANGE_STATUSES else "newly_observed",
        "issuer_id": issuer_id,
        "ticker": ticker,
        "issuer_name": issuer_name,
        "what_happened": str(what_happened),
        "available_at": available_at,
        "observed_at": observed_at or utc_now_iso(),
        "source": dict(source or {}),
        "source_ids": list(source_ids or []),
        "previous_expectation": previous_expectation,
        "what_changed": what_changed,
        "financial_significance": financial_significance,
        "thesis_implication": thesis_implication,
        "confidence": confidence,
        "uncertainty": uncertainty,
        "monitor_next": list(monitor_next or []),
        "dedup_group": dedup_group,
        "event_id": event_id,
        "evidence_basis": evidence_basis if evidence_basis in EVIDENCE_BASES else "qualitative_only",
        "transmission": transmission if transmission is not None else {},
        "portfolio_exposure": dict(portfolio_exposure or {}),
        "materiality": dict(materiality or {"level": priority, "reasons": [], "rules": []}),
        "payload": dict(payload or {}),
    }


def priority_rank(level: str | None) -> int:
    """Return the sort rank for an attention level (critical first)."""
    return ATTENTION_RANK.get(str(level or "informational"), len(ATTENTION_LEVELS))


def _recency_key(value: Any) -> float:
    parsed = parse_datetime(value)
    return parsed.timestamp() if parsed else 0.0


def sort_developments(developments: list[dict]) -> list[dict]:
    """Sort developments by attention level then recency (newest first)."""
    return sorted(
        [row for row in developments or [] if isinstance(row, dict)],
        key=lambda row: (
            priority_rank(row.get("priority")),
            -_recency_key(row.get("available_at") or row.get("observed_at")),
            str(row.get("development_id") or ""),
        ),
    )


__all__ = [
    "ATTENTION_LEVELS",
    "ATTENTION_RANK",
    "BRIEFING_SCHEMA",
    "CHANGE_STATUSES",
    "COMPONENT_IDS",
    "DECISION_STATES",
    "DEFAULT_REPORT_DIR",
    "DEFAULT_TIMEZONE",
    "DEVELOPMENT_SCHEMA",
    "EVIDENCE_BASES",
    "MARKET_STATES",
    "ROUNDING",
    "SESSIONS",
    "SNAPSHOT_SCHEMA",
    "STATE_SCHEMA",
    "THESIS_STATES",
    "THESIS_STATE_ALIASES",
    "as_dict",
    "as_list",
    "as_of_text",
    "bounded_text",
    "canonical_json",
    "compact_value",
    "date_text",
    "first_present",
    "iso_utc",
    "limited",
    "make_development",
    "parse_datetime",
    "priority_rank",
    "record_rows",
    "relative_change",
    "round_or_none",
    "rounded_number",
    "sha256_json",
    "short_hash",
    "sort_developments",
    "utc_now",
    "utc_now_iso",
]
