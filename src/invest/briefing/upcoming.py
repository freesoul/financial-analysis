"""Upcoming-events calendar (24h / 7d / 30d) built only from recorded dated evidence.

Dates are never fabricated: an item enters a bucket only when its supplied
evidence carries an explicit date or a clearly-labelled cadence-derived
(``estimated``) date. Vague/conditional items go to ``unknown_date`` with
``date_type="uncertain"``. Point-in-time event handling, timelines and duration
reuse :mod:`invest.analysis.event_registry` and
:mod:`invest.analysis.event_duration`; fiscal-cadence derivation reuses the
disclosed fiscal-calendar/distribution shapes from ``fiscal_calendar`` and
``distributions`` summaries when they are present in the supplied documents.
"""

from __future__ import annotations

import calendar as _calendar
import re
from datetime import UTC, datetime, time, timedelta
from datetime import date as date_cls
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..analysis.event_duration import assess_event_duration
from ..analysis.event_registry import event_timeline, point_in_time_event
from .contracts import DEFAULT_TIMEZONE, first_present, parse_datetime, round_or_none

_DATE_FIELDS = (
    "next_earnings_date",
    "earnings_date",
    "earnings_release_date",
    "report_date",
    "scheduled_date",
    "event_date",
    "calendar_date",
    "release_date",
    "decision_date",
    "meeting_date",
    "effective_date",
    "expiration_date",
    "review_date",
    "next_review_date",
    "ex_dividend_date",
    "ex_date",
    "dividend_date",
    "payment_date",
    "pay_date",
    "record_date",
    "maturity_date",
    "debt_maturity_date",
    "shareholder_meeting_date",
    "annual_meeting_date",
    "investor_day_date",
    "court_date",
    "hearing_date",
    "deadline",
    "filing_deadline",
    "date",
    "datetime",
    "timestamp",
)
_PAST_DATE_FIELDS = ("last_earnings_date", "previous_earnings_date", "last_ex_dividend_date", "last_dividend_date", "last_report_date")
_CATEGORY_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("earnings", ("earning", "results release", "quarterly results", "fiscal calendar")),
    ("dividend", ("ex-dividend", "ex dividend", "dividend payment", "distribution payment", "record date")),
    ("debt_maturity", ("maturity", "debt due", "bond maturity", "loan maturity")),
    ("shareholder_meeting", ("shareholder meeting", "annual general meeting", " agm", "general meeting")),
    ("investor_day", ("investor day", "capital markets day")),
    ("regulatory_deadline", ("regulat", "deadline", "court", "hearing", "ruling", "approval", "filing due")),
    ("central_bank_decision", ("central bank", "fomc", "monetary policy", "rate decision", "ecb meeting", "fed meeting")),
    ("inflation_release", ("inflation", "cpi", "hicp", "pce price")),
    ("employment_release", ("employment", "unemployment", "payrolls", "jobless")),
    ("industry_event", ("conference", "industry event", "product launch", "trade fair")),
]
_MACRO_CATEGORIES = {"central_bank_decision", "inflation_release", "employment_release"}


def _tz(name: str) -> tuple[ZoneInfo, bool]:
    """Return (zone, ok) for a timezone name."""
    try:
        return ZoneInfo(name or DEFAULT_TIMEZONE), True
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC"), False


def _num(value: Any) -> float | None:
    return round_or_none(value, 6)


def _add_months(day: date_cls, months: int) -> date_cls:
    """Add calendar months to a date (clamped to the target month length)."""
    index = day.year * 12 + (day.month - 1) + months
    year, month = divmod(index, 12)
    month += 1
    last = _calendar.monthrange(year, month)[1]
    return date_cls(year, month, min(day.day, last))


def _parse_when(value: Any, tz: ZoneInfo) -> datetime | None:
    """Parse a date/datetime value; date-only means local midnight in ``tz``."""
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=tz)
    if isinstance(value, date_cls):
        return datetime.combine(value, time.min, tzinfo=tz)
    text = str(value or "").strip()
    if not text:
        return None
    parsed = parse_datetime(text, default_tz=tz)
    return parsed


def _explicit_date(row: dict[str, Any]) -> tuple[Any, str] | None:
    """Return (value, field) for the first explicit date field in a record."""
    for field in _DATE_FIELDS:
        value = row.get(field)
        if value is not None and str(value).strip() != "" and _parse_when(value, ZoneInfo("UTC")) is not None:
            return value, field
    return None


def _category_for(row: dict[str, Any], field: str) -> str:  # pylint: disable=too-many-return-statements
    """Classify an upcoming item from explicit category fields or title keywords."""
    explicit = str(first_present(row, "category", "event_category", "subcategory", "type", "kind") or "").lower()
    mapping = {
        "earnings": "earnings",
        "dividend": "dividend",
        "ex_dividend": "dividend",
        "distribution": "dividend",
        "debt_maturity": "debt_maturity",
        "shareholder_meeting": "shareholder_meeting",
        "investor_day": "investor_day",
        "regulatory_deadline": "regulatory_deadline",
        "central_bank_decision": "central_bank_decision",
        "inflation_release": "inflation_release",
        "employment_release": "employment_release",
        "industry_event": "industry_event",
    }
    for token, category in mapping.items():
        if token in explicit:
            return category
    field_categories = {
        "next_earnings_date": "earnings",
        "earnings_date": "earnings",
        "earnings_release_date": "earnings",
        "report_date": "earnings",
        "ex_dividend_date": "dividend",
        "ex_date": "dividend",
        "dividend_date": "dividend",
        "payment_date": "dividend",
        "pay_date": "dividend",
        "record_date": "dividend",
        "maturity_date": "debt_maturity",
        "debt_maturity_date": "debt_maturity",
        "shareholder_meeting_date": "shareholder_meeting",
        "annual_meeting_date": "shareholder_meeting",
        "investor_day_date": "investor_day",
    }
    if field in field_categories:
        return field_categories[field]
    if "earning" in field:
        return "earnings"
    if "dividend" in field:
        return "dividend"
    if "maturity" in field:
        return "debt_maturity"
    if "meeting" in field and "shareholder" in field:
        return "shareholder_meeting"
    if "investor" in field:
        return "investor_day"
    if field in ("effective_date", "expiration_date", "review_date", "next_review_date"):
        return "regulatory_deadline"
    text = " ".join(str(row.get(k) or "") for k in ("title", "name", "description", "summary")).lower()
    if "dividend" in text or "ex-dividend" in text:
        return "dividend"
    for category, keywords in _CATEGORY_KEYWORDS:
        if any(keyword in text for keyword in keywords):
            return category
    if explicit:
        return explicit.replace(" ", "_")[:40]
    return "scheduled_event"


def _issuer_identity(row: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """Merge issuer identity from a record and its walker context."""
    merged = {**context, **{k: v for k, v in row.items() if v is not None}}
    ticker = first_present(merged, "ticker", "symbol", "listing_id")
    issuer_id = first_present(merged, "issuer_id", "company_id", "canonical_issuer_key") or ticker
    return {
        "issuer_id": str(issuer_id) if issuer_id else None,
        "ticker": str(ticker).split(".", maxsplit=1)[0].upper() if ticker else None,
        "name": first_present(merged, "name", "issuer_name", "company_name"),
    }


def _thesis_for(summary: dict[str, Any] | None) -> str | None:  # pylint: disable=too-many-return-statements
    """Extract a supplied thesis assumption string for one issuer, if present."""
    if not summary:
        return None
    for key in ("current_thesis_assumption", "thesis_assumption", "current_thesis", "investment_thesis"):
        value = summary.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, dict):
            text = first_present(value, "summary", "assumption", "statement", "text")
            if text:
                return str(text)
    thesis = summary.get("thesis") if isinstance(summary.get("thesis"), dict) else {}
    for key in ("summary", "assumption", "statement", "current_assumption"):
        if thesis.get(key):
            return str(thesis[key])
    assumptions = summary.get("key_assumptions") or summary.get("assumptions")
    if isinstance(assumptions, list) and assumptions:
        first = assumptions[0]
        if isinstance(first, str):
            return first
        if isinstance(first, dict):
            text = first_present(first, "assumption", "statement", "text", "description")
            if text:
                return str(text)
    return None


def _surprise_templates(category: str, thesis: str | None) -> tuple[str, str, list[str]]:
    """Return (positive_surprise, negative_surprise, indicators) — what would surprise, not a forecast."""
    base = (
        "relative to the assumptions already in the supplied thesis"
        if thesis
        else "relative to currently recorded expectations in the supplied evidence (no numeric consensus was supplied, so no numeric surprise threshold is stated)"
    )
    if category == "earnings":
        return (
            f"Reported results/guidance materially above the current thesis assumption ({base}).",
            f"Reported results/guidance materially below the current thesis assumption ({base}).",
            ["reported revenue/margin versus thesis assumption", "guidance or outlook language changes", "one-offs versus underlying performance disclosure"],
        )
    if category == "dividend":
        return (
            f"Declaration/payment terms more favorable than the recorded assumption ({base}).",
            f"Declaration/payment terms less favorable than the recorded assumption ({base}); an ex-date alone is not income news.",
            ["declared amount and currency", "ex-date/record-date/payment-date sequence", "special versus ordinary designation"],
        )
    if category in _MACRO_CATEGORIES:
        return (
            "Outcome on the favorable side of the recorded assumption for growth/liquidity (direction stated at the event, not forecast here).",
            "Outcome on the adverse side of the recorded assumption for growth/liquidity (direction stated at the event, not forecast here).",
            ["actual print/decision versus the prior recorded assumption", "immediate yield/FX/commodity reaction fields supplied by market data", "follow-up communication supplied"],
        )
    if category == "debt_maturity":
        return (
            "Refinancing/extension terms disclosed on better-than-assumed conditions.",
            "Refinancing disclosed on worse-than-assumed conditions or repayment pressure above assumption.",
            ["new maturity/pricing disclosure", "covenant or security changes", "cash repayment versus refinancing split"],
        )
    return (
        f"Outcome more favorable than the current thesis assumption ({base}).",
        f"Outcome less favorable than the current thesis assumption ({base}).",
        ["primary-source outcome disclosure", "implementation/effective-date confirmation", "company-specific applicability confirmation"],
    )


def _make_event(  # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
    *,
    when: datetime,
    date_type: str,
    category: str,
    title: str,
    identity: dict[str, Any],
    raw: dict[str, Any],
    source: dict[str, Any],
    basis: str,
    thesis: str | None,
    holdings: list[dict[str, Any]],
    tz: ZoneInfo,
) -> dict[str, Any]:
    """Build one normalized upcoming-event record."""
    positive, negative, indicators = _surprise_templates(category, thesis)
    consensus = first_present(raw, "expected_value", "consensus", "estimate", "expected_outcome")
    why = str(first_present(raw, "why_it_matters", "description", "summary") or "")
    if not why:
        why_by_category = {
            "earnings": "Scheduled results can confirm or challenge the revenue/margin/guidance assumptions in the current thesis.",
            "dividend": "Ex-dividend/payment timing affects entitlement and cash timing; the amount must come from disclosure, not this calendar.",
            "debt_maturity": "Scheduled maturity can require repayment or refinancing; terms must be monitored at disclosure.",
            "central_bank_decision": "Policy decision can move discount rates, yields and FX; company sensitivity remains issuer-specific.",
            "inflation_release": "Inflation print updates price-pressure and policy-path evidence.",
            "employment_release": "Employment print updates labor/income evidence.",
            "regulatory_deadline": "Deadline/decision can change legal applicability or timing for covered activities.",
            "shareholder_meeting": "Meeting outcomes can affect governance or approved corporate actions as disclosed.",
            "investor_day": "Investor-day disclosures can update medium-term assumptions if management provides them.",
            "industry_event": "Industry event may contain disclosures relevant to covered issuers as sourced.",
        }
        why = why_by_category.get(category, "Scheduled item with a recorded date in the supplied evidence; relevance must be confirmed from the primary outcome disclosure.")
    affected = [identity] if identity.get("issuer_id") or identity.get("ticker") else []
    if category in _MACRO_CATEGORIES and holdings and not affected:
        affected = [{"issuer_id": h.get("issuer_id"), "ticker": h.get("ticker"), "name": h.get("name"), "held": True, "applicability": "unresolved_company_specific_sensitivity"} for h in holdings]
    return {
        "date": when.astimezone(tz).date().isoformat(),
        "datetime": when.astimezone(tz).isoformat(),
        "date_type": date_type,
        "category": category,
        "title": title,
        "issuers": affected,
        "affected_issuers": affected,
        "holdings_affected": [h for h in holdings if identity.get("ticker") and str(h.get("ticker") or "").upper() == identity["ticker"]]
        if identity.get("ticker")
        else ([] if category not in _MACRO_CATEGORIES else holdings),
        "why_it_matters": why,
        "current_thesis_assumption": thesis,
        "positive_surprise": positive,
        "negative_surprise": negative,
        "indicators_to_monitor": indicators,
        "expected_value_supplied": str(consensus) if consensus is not None else None,
        "source": source,
        "provenance": {**source, "basis": basis, "raw_date_field": raw.get("_date_field")},
        "basis": basis,
        "confidence": "high" if date_type == "confirmed" else ("medium_low" if date_type == "estimated" else "low"),
    }


def _holdings_from_portfolio(portfolio: Any) -> list[dict[str, Any]]:
    """Return compact held-issuer identities from a portfolio dict/list, if supplied."""
    rows: list[Any] = []
    if isinstance(portfolio, dict):
        rows = portfolio.get("positions") or portfolio.get("holdings") or portfolio.get("computed_positions") or []
        if not rows and isinstance(portfolio.get("computed"), dict):
            rows = portfolio["computed"].get("positions") or []
    elif isinstance(portfolio, list):
        rows = portfolio
    holdings = []
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict):
            ticker = first_present(row, "ticker", "symbol", "listing_id")
            holdings.append(
                {
                    "issuer_id": str(first_present(row, "issuer_id", "company_id") or ticker) if (row.get("issuer_id") or ticker) else None,
                    "ticker": str(ticker).split(".", maxsplit=1)[0].upper() if ticker else None,
                    "name": first_present(row, "name", "issuer_name"),
                }
            )
    return holdings


def _summary_map(company_summaries: Any, analyses: Any) -> dict[str, dict[str, Any]]:
    """Merge summaries/analyses into an upper-case-keyed lookup."""
    mapping: dict[str, dict[str, Any]] = {}
    for container in (company_summaries, analyses):
        if isinstance(container, dict):
            for key, value in container.items():
                if isinstance(value, dict):
                    mapping[str(key).upper()] = value
                    ticker = str(first_present(value, "ticker", "symbol") or "").upper()
                    if ticker:
                        mapping[ticker] = value
        elif isinstance(container, list):
            for value in container:
                if isinstance(value, dict):
                    key = str(first_present(value, "issuer_id", "ticker", "company_id", "symbol") or "").upper()
                    if key:
                        mapping[key] = value
    return mapping


_WALK_SKIP_KEYS = frozenset(
    {
        "prices",
        "fx",
        "fx_rate_history",
        "fx_rates",
        "market_price_history",
        "price_history",
        "history",
        "historical_balances",
        "lots",
        "transactions",
        "cash_positions",
        "pending_orders",
        "corporate_actions",
        "lookthrough_holdings",
        "imports",
        "accounts",
        "instruments",
        "listings",
        "issuers",
        "instrument_metadata",
        "market_data_evidence",
        "fx_evidence",
        "coverage",
        "snapshots",
        "sources",
        "source_references",
        "dependencies",
        "red_flags",
        "news",
        "evidence",
        "research_priorities",
    }
)


def _walk_records(  # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-branches,too-many-statements
    node: Any,
    *,
    label: str,
    context: dict[str, Any],
    depth: int,
    out: list[dict[str, Any]],
    tz: ZoneInfo,
) -> None:
    """Walk supplied structures collecting dated record dicts with issuer context."""
    if depth > 8 or node is None:
        return
    if isinstance(node, list):
        for item in node:
            _walk_records(item, label=label, context=context, depth=depth + 1, out=out, tz=tz)
        return
    if not isinstance(node, dict):
        return
    identity_here = _issuer_identity(node, context)
    explicit = _explicit_date(node)
    # A bare issuer "name" (e.g. a portfolio position) is not an event title; require
    # an event title, a category hint, or a semantically specific date field.
    has_event_title = bool(node.get("title") or node.get("event_title"))
    category_hint = str(first_present(node, "category", "event_category", "type", "kind") or "")
    looks_like_event = bool(explicit and (has_event_title or category_hint or node.get("_date_field")))
    if explicit and explicit[1] not in ("date", "datetime", "timestamp"):
        looks_like_event = True
    if explicit and explicit[1] in ("date", "datetime", "timestamp") and not has_event_title:
        # Generic observation dates (e.g. macro indicators in a conditions
        # report) are not calendar events without an event title.
        looks_like_event = False
    if explicit and looks_like_event and _parse_when(explicit[0], tz) is not None:
        record = dict(node)
        record["_date_field"] = explicit[1]
        record["_explicit_date_value"] = explicit[0]
        record["_source_label"] = label
        record["_context_identity"] = {k: v for k, v in identity_here.items() if v is not None}
        out.append(record)
    # Cadence derivation anchors (past disclosed dates) are kept separately by the caller via fields.
    for key, value in node.items():
        if str(key).casefold() in _WALK_SKIP_KEYS:
            continue
        child_context = dict(identity_here)
        # Dict keys are often the issuer identifier in summary maps.
        if isinstance(value, dict) and key and str(key) not in ("positions", "holdings"):
            maybe_ticker = str(key).split(".", maxsplit=1)[0]
            if maybe_ticker.isupper() and 1 <= len(maybe_ticker) <= 12 and " " not in maybe_ticker:
                child_context = {**child_context, "ticker": maybe_ticker, "issuer_id": child_context.get("issuer_id") or maybe_ticker}
        _walk_records(value, label=label, context=child_context, depth=depth + 1, out=out, tz=tz)


def _collect_dict_rows(node: Any, out: list[dict[str, Any]], depth: int) -> None:
    """Append every dict contained in ``node`` (bounded depth) to ``out``."""
    if depth > 6:
        return
    if isinstance(node, dict):
        out.append(node)
        for value in node.values():
            _collect_dict_rows(value, out, depth + 1)
    elif isinstance(node, list):
        for value in node:
            _collect_dict_rows(value, out, depth + 1)


def _derived_cadence_events(  # pylint: disable=too-many-locals,too-many-branches
    *,
    summaries: dict[str, dict[str, Any]],
    explicit_records: list[dict[str, Any]],
    tz: ZoneInfo,
) -> list[dict[str, Any]]:
    """Derive estimated next dates from supplied past disclosed dates and fiscal cadence.

    Only anchors actually present in summaries (last earnings/report date, or a
    disclosed fiscal period-end pattern) are used. The derived date is labelled
    ``estimated`` — the real announcement date remains unconfirmed.
    """
    derived: list[dict[str, Any]] = []
    explicit_keys = {(str(r.get("_context_identity", {}).get("ticker") or "").upper(), _category_for(r, str(r.get("_date_field") or ""))) for r in explicit_records}
    for map_key, summary in sorted(summaries.items()):
        if not isinstance(summary, dict):
            continue
        identity = _issuer_identity(summary, {})
        search_rows: list[dict[str, Any]] = []
        _collect_dict_rows(summary, search_rows, 0)
        for row in search_rows:
            for field in _PAST_DATE_FIELDS:
                raw_value = row.get(field)
                if raw_value is None:
                    continue
                anchor = _parse_when(raw_value, tz)
                if anchor is None:
                    continue
                category = "dividend" if "dividend" in field or "ex" in field else "earnings"
                if (str(identity.get("ticker") or map_key).upper(), category) in explicit_keys:
                    continue
                if category == "earnings":
                    candidate = datetime.combine(_add_months(anchor.date(), 3), time.min, tzinfo=tz)
                    basis = f"quarterly cadence derived from supplied disclosed report/earnings date {anchor.date().isoformat()} ({field}); actual announcement date not confirmed"
                    title = f"{identity.get('ticker') or map_key} earnings (estimated cadence)"
                else:
                    candidate = datetime.combine(anchor.date() + timedelta(days=365), time.min, tzinfo=tz)
                    basis = f"annual frequency derived from supplied disclosed dividend/ex-date {anchor.date().isoformat()} ({field}); next ex/payment date not confirmed"
                    title = f"{identity.get('ticker') or map_key} ex-dividend (estimated annual frequency)"
                derived.append(
                    {
                        "_derived_when": candidate,
                        "_derived_category": category,
                        "_derived_title": title,
                        "_derived_basis": basis,
                        "_context_identity": identity,
                        "_source_label": "company_summary_cadence_derivation",
                        "_raw_anchor_field": field,
                        "_raw_anchor_value": str(raw_value),
                    }
                )
                break
    return derived


def _event_items_from_events(
    events: list[dict] | None, *, as_of: datetime, tz: ZoneInfo, summaries: dict[str, dict[str, Any]], holdings: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[str]]:
    """Build upcoming items from supplied event-registry/event dicts with duration reuse."""
    items: list[dict[str, Any]] = []
    notes: list[str] = []
    if not isinstance(events, list):
        return items, ["events_not_supplied; event/regulatory dates are taken only from other supplied evidence"]
    as_of_iso = as_of.astimezone(UTC).isoformat().replace("+00:00", "Z")
    for raw in events:
        if not isinstance(raw, dict):
            continue
        snapshot = point_in_time_event(raw, as_of=as_of_iso) if raw.get("versions") else dict(raw)
        if snapshot is None:
            notes.append("one supplied event was not known at as_of (point_in_time_event) and was excluded")
            continue
        lifecycle = str(snapshot.get("lifecycle_status") or "announced")
        if lifecycle in ("resolved", "expired", "reversed", "superseded"):
            notes.append(f"event {snapshot.get('canonical_event_id') or snapshot.get('title')} is {lifecycle} at as_of; no future date is projected from it")
            continue
        try:
            duration = assess_event_duration(snapshot, as_of=as_of_iso)
        except (ValueError, TypeError, KeyError):
            duration = {}
        # Timeline preserves suspension/escalation distinctions across versions.
        timeline_note = ""
        if snapshot.get("versions"):
            try:
                timeline = event_timeline(snapshot, as_of=as_of_iso)
                statuses = [str(r.get("lifecycle_status")) for r in (timeline.get("timeline") or []) if r.get("lifecycle_status")]
                if statuses:
                    timeline_note = f"timeline statuses: {' -> '.join(statuses)}"
            except (ValueError, TypeError, KeyError):
                timeline_note = ""
        candidate_dates: list[tuple[Any, str]] = []
        for review in duration.get("scheduled_review_dates") or []:
            if isinstance(review, dict) and review.get("date"):
                candidate_dates.append((review["date"], "scheduled_review_dates"))
        upcoming_decisions = duration.get("upcoming_decisions") or snapshot.get("upcoming_decisions") or []
        if isinstance(upcoming_decisions, list):
            for row in upcoming_decisions:
                if isinstance(row, dict) and row.get("date_or_trigger"):
                    candidate_dates.append((row["date_or_trigger"], "upcoming_decisions"))
        for field in ("effective_date", "expiration_date", "review_date", "next_review_date", "scheduled_date", "event_date"):
            parameters = snapshot.get("parameters") if isinstance(snapshot.get("parameters"), dict) else {}
            value = snapshot.get(field) or parameters.get(field)
            if value:
                candidate_dates.append((value, field))
        title = str(snapshot.get("title") or raw.get("title") or "Scheduled event item")
        category = _category_for(snapshot, "scheduled_date")
        if category == "scheduled_event":
            category = str(snapshot.get("event_category") or "regulatory_deadline")
        identity = _issuer_identity(snapshot, {})
        summary = summaries.get(str(identity.get("ticker") or "").upper()) or summaries.get(str(identity.get("issuer_id") or "").upper())
        thesis = _thesis_for(summary)
        for value, field in candidate_dates:
            when = _parse_when(value, tz)
            if when is None:
                continue
            date_type = "uncertain" if lifecycle in ("suspended", "delayed", "challenged") else "confirmed"
            source = {
                "kind": "supplied_event",
                "event_id": snapshot.get("canonical_event_id") or snapshot.get("event_id"),
                "lifecycle_status": lifecycle,
                "lifecycle_label": lifecycle,
                "duration_basis": duration.get("basis") if isinstance(duration, dict) else None,
                "timeline": timeline_note or None,
                "date_field": field,
                "suspension_or_resolution_note": ("suspended/challenged at as_of; date is conditional" if lifecycle in ("suspended", "challenged", "delayed") else None),
            }
            event_row = _make_event(
                when=when,
                date_type=date_type,
                category=category,
                title=title,
                identity=identity,
                raw={**snapshot, "_date_field": field},
                source=source,
                basis=f"explicit date ({field}) in supplied event; assess_event_duration basis={duration.get('basis') if isinstance(duration, dict) else 'unknown'}; {timeline_note}".strip(),
                thesis=thesis,
                holdings=holdings,
                tz=tz,
            )
            items.append(event_row)
    return items, notes


def build_upcoming_events(  # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals,too-many-branches,too-many-statements
    *,
    portfolio: dict | None = None,
    company_summaries: dict | None = None,
    analyses: dict | None = None,
    watchlist: list | None = None,
    conditions: dict | None = None,
    events: list[dict] | None = None,
    as_of: Any = None,
    timezone_name: str = DEFAULT_TIMEZONE,
    market_data: dict | None = None,
) -> dict[str, Any]:
    """Build 24h/7d/30d upcoming-event buckets relative to ``as_of`` from supplied evidence only.

    Bucket horizons are absolute elapsed time from the cutoff (24h, 7x24h,
    30x24h) in the investor timezone, so DST transitions do not shift a bucket
    by a wall-clock hour. Date-only values mean local midnight. No date is
    fabricated: explicit dates are ``confirmed`` (or ``uncertain`` when the
    event lifecycle makes them conditional), cadence-derived dates are
    ``estimated``, and dateless/vague items stay in ``unknown_date``.
    """
    tz, tz_ok = _tz(timezone_name)
    anchor = _parse_when(as_of, tz) if as_of is not None else datetime.now(UTC)
    anchor_local = anchor.astimezone(tz)
    holdings = _holdings_from_portfolio(portfolio)
    if watchlist and not holdings:
        holdings = _holdings_from_portfolio(watchlist)
    summaries = _summary_map(company_summaries, analyses)
    missing_notes: list[str] = []
    if not tz_ok:
        missing_notes.append(f"timezone_name {timezone_name!r} not available; UTC used and flagged")

    records: list[dict[str, Any]] = []
    sources_considered: list[str] = []
    for label, container in (
        ("portfolio", portfolio),
        ("company_summaries", company_summaries),
        ("analyses", analyses),
        ("watchlist", watchlist),
        ("conditions", conditions),
        ("market_data", market_data),
    ):
        if container is not None:
            sources_considered.append(label)
            _walk_records(container, label=label, context={}, depth=0, out=records, tz=tz)
    if not sources_considered:
        missing_notes.append("no portfolio/summary/analysis/conditions/market evidence supplied")

    built: list[dict[str, Any]] = []
    for record in records:
        field = str(record.get("_date_field") or "")
        raw_value = record.get("_explicit_date_value") or record.get(field)
        when = _parse_when(raw_value, tz)
        if when is None:
            continue
        # Fiscal period ends are not announcement dates: without an explicit
        # earnings/report semantic they are not promoted to earnings events.
        if field == "period_end":
            continue
        category = _category_for(record, field)
        identity = _issuer_identity(record, record.get("_context_identity") or {})
        summary = summaries.get(str(identity.get("ticker") or "").upper()) or summaries.get(str(identity.get("issuer_id") or "").upper())
        thesis = _thesis_for(summary)
        explicit_source = first_present(record, "source_url", "source", "evidence_id", "url", "filing_source", "provider")
        approximate = bool(record.get("approximate") or record.get("is_approximate") or record.get("estimated"))
        field_is_scheduled = any(token in field for token in ("next_", "scheduled", "ex_", "maturity", "meeting_date", "investor_day", "deadline", "decision"))
        if approximate:
            date_type = "estimated"
        elif field_is_scheduled or explicit_source or record.get("_source_label") in ("conditions", "market_data"):
            date_type = "confirmed" if not approximate else "estimated"
        elif field in ("date", "datetime", "timestamp") and record.get("_source_label") == "events":
            date_type = "confirmed"
        else:
            date_type = "estimated" if field in ("report_date", "earnings_date", "payment_date", "effective_date") else "confirmed"
        if str(record.get("date_type") or "").lower() in ("estimated", "uncertain", "confirmed"):
            date_type = str(record["date_type"]).lower()
        title = str(first_present(record, "title", "name", "event_title") or f"{category.replace('_', ' ').title()} ({field})")
        source = {
            "kind": record.get("_source_label"),
            "date_field": field,
            "evidence_id": first_present(record, "evidence_id", "id"),
            "source_url": first_present(record, "source_url", "url"),
            "provider": record.get("provider") if isinstance(record.get("provider"), str) else None,
            "source_supplied": str(explicit_source)[:200] if explicit_source and not isinstance(explicit_source, dict) else (explicit_source if isinstance(explicit_source, dict) else None),
        }
        built.append(
            _make_event(
                when=when,
                date_type=date_type,
                category=category,
                title=title,
                identity=identity,
                raw=record,
                source=source,
                basis=f"explicit {field}={str(raw_value)[:40]} in supplied {record.get('_source_label')} evidence",
                thesis=thesis,
                holdings=holdings,
                tz=tz,
            )
        )

    # Cadence-derived estimates from supplied past disclosed dates.
    for derived in _derived_cadence_events(summaries=summaries, explicit_records=records, tz=tz):
        identity = derived.get("_context_identity") or {}
        summary = summaries.get(str(identity.get("ticker") or "").upper()) or summaries.get(str(identity.get("issuer_id") or "").upper())
        built.append(
            _make_event(
                when=derived["_derived_when"],
                date_type="estimated",
                category=str(derived["_derived_category"]),
                title=str(derived["_derived_title"]),
                identity=identity,
                raw={},
                source={
                    "kind": "cadence_derivation_from_supplied_disclosure",
                    "anchor_field": derived.get("_raw_anchor_field"),
                    "anchor_value": derived.get("_raw_anchor_value"),
                },
                basis=str(derived["_derived_basis"]),
                thesis=_thesis_for(summary),
                holdings=holdings,
                tz=tz,
            )
        )

    event_items, event_notes = _event_items_from_events(events, as_of=anchor_local, tz=tz, summaries=summaries, holdings=holdings)
    missing_notes.extend(event_notes)
    if isinstance(events, list):
        sources_considered.append("events")
    built.extend(event_items)

    # Vague but supplied items without a parseable date -> unknown_date (uncertain), never bucketed by guess.
    unknown_rows: list[dict[str, Any]] = []

    def collect_vague(node: Any, depth: int) -> None:
        if depth > 6:
            return
        if isinstance(node, dict):
            text = " ".join(str(node.get(k) or "") for k in ("title", "description", "note", "summary"))
            vague = bool(re.search(r"\b(expected|soon|coming weeks|to be announced|tba|tentative|scheduled soon)\b", text, re.IGNORECASE))
            if vague and not _explicit_date(node):
                title = str(first_present(node, "title", "name") or "Scheduled item (no date supplied)")
                unknown_rows.append(
                    {
                        "date": None,
                        "datetime": None,
                        "date_type": "uncertain",
                        "category": _category_for(node, ""),
                        "title": title,
                        "issuers": [],
                        "affected_issuers": [],
                        "holdings_affected": [],
                        "why_it_matters": "Supplied evidence mentions timing vaguely without a date; it is kept in unknown_date rather than assigned a fabricated date.",
                        "current_thesis_assumption": None,
                        "positive_surprise": None,
                        "negative_surprise": None,
                        "indicators_to_monitor": ["primary-source dated announcement"],
                        "source": {"kind": "vague_supplied_item"},
                        "provenance": {"basis": "vague/conditional timing in supplied evidence; no date present"},
                        "basis": "vague/conditional timing in supplied evidence; no date present",
                        "confidence": "low",
                    }
                )
                return
            for value in node.values():
                collect_vague(value, depth + 1)
        elif isinstance(node, list):
            for value in node:
                collect_vague(value, depth + 1)

    for container in (company_summaries, analyses, conditions, events):
        if container is not None:
            collect_vague(container, 0)

    # De-duplicate by (local date, category, ticker, normalized title), confirmed wins.
    rank = {"confirmed": 0, "estimated": 1, "uncertain": 2}
    deduped: dict[tuple[Any, ...], dict[str, Any]] = {}
    for row in built:
        ticker = ""
        if row.get("affected_issuers"):
            ticker = str((row["affected_issuers"][0] or {}).get("ticker") or (row["affected_issuers"][0] or {}).get("issuer_id") or "")
        key = (row.get("date"), row.get("category"), ticker.upper(), re.sub(r"\s+", " ", str(row.get("title") or "").lower()).strip()[:80])
        existing = deduped.get(key)
        if existing is None or rank.get(str(row.get("date_type")), 9) < rank.get(str(existing.get("date_type")), 9):
            deduped[key] = row
    built = list(deduped.values())

    anchor_utc = anchor_local.astimezone(UTC)
    horizon_24 = anchor_utc + timedelta(hours=24)
    horizon_7 = anchor_utc + timedelta(days=7)
    horizon_30 = anchor_utc + timedelta(days=30)
    buckets: dict[str, list[dict[str, Any]]] = {"next_24_hours": [], "next_7_days": [], "next_30_days": [], "beyond": [], "unknown_date": [], "past": []}
    for row in built:
        when_utc = parse_datetime(row.get("datetime"))
        if when_utc is None:
            buckets["unknown_date"].append(row)
            continue
        if when_utc <= anchor_utc:
            bucket = "past"
        elif when_utc <= horizon_24:
            bucket = "next_24_hours"
        elif when_utc <= horizon_7:
            bucket = "next_7_days"
        elif when_utc <= horizon_30:
            bucket = "next_30_days"
        else:
            bucket = "beyond"
        row["bucket"] = bucket
        buckets[bucket].append(row)
    for row in unknown_rows:
        row["bucket"] = "unknown_date"
        buckets["unknown_date"].append(row)
    for bucket_rows in buckets.values():
        bucket_rows.sort(key=lambda r: (str(r.get("datetime") or "9999"), str(r.get("category") or ""), str(r.get("title") or "")))

    if not built and not unknown_rows:
        missing_notes.append("no reliable dated calendar evidence found in the supplied portfolio/summaries/analyses/conditions/events; buckets are empty and no dates were fabricated")
    for label in ("company_summaries", "analyses"):
        if label not in sources_considered:
            missing_notes.append(f"{label}_not_supplied; earnings/dividend/maturity dates cannot be confirmed without it")
    if conditions is None:
        missing_notes.append("conditions_not_supplied; central-bank/release dates cannot be confirmed without explicit calendar evidence")
    status = "available" if built else ("partial" if unknown_rows else "unavailable")
    return {
        "schema": "m7_6_upcoming_events_v1",
        "status": status,
        "as_of": anchor_local.isoformat(),
        "as_of_utc": anchor_utc.isoformat().replace("+00:00", "Z"),
        "timezone": timezone_name,
        "timezone_valid": tz_ok,
        "buckets": buckets,
        "next_24_hours": buckets["next_24_hours"],
        "next_7_days": buckets["next_7_days"],
        "next_30_days": buckets["next_30_days"],
        "next_24h": buckets["next_24_hours"],
        "next_7d": buckets["next_7_days"],
        "next_30d": buckets["next_30_days"],
        "counts": {key: len(value) for key, value in buckets.items()},
        "missing_evidence": missing_notes,
        "sources_considered": sources_considered,
        "horizons": {
            "next_24_hours_end_utc": horizon_24.isoformat().replace("+00:00", "Z"),
            "next_7_days_end_utc": horizon_7.isoformat().replace("+00:00", "Z"),
            "next_30_days_end_utc": horizon_30.isoformat().replace("+00:00", "Z"),
            "basis": "absolute elapsed time from as_of (24h / 7x24h / 30x24h); date-only values are local midnight",
        },
        "limitations": [
            "Only dates actually present (or clearly cadence-derived and labelled estimated) in supplied evidence are bucketed; expected outcomes are never forecast.",
            "Fiscal period-end dates are not promoted to earnings announcement dates.",
            "Macro/central-bank items list held issuers with unresolved company-specific sensitivity unless a summary supplies issuer evidence.",
        ],
        "note": "Empty buckets mean missing calendar evidence (see missing_evidence), not that no corporate/macro events occur.",
    }


__all__ = ["build_upcoming_events"]
