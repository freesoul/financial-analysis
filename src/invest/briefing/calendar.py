"""Market calendar and session logic for the daily briefing.

Rules and holidays (2025-2028) live in ``data/briefing/calendars.json``; this
module only interprets them with :mod:`zoneinfo`, so daylight-saving
transitions in Europe and New York (which start on different weeks) are
handled by the IANA tz database rather than by fixed offsets.
"""

from __future__ import annotations

import os
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..resources import data_json
from .contracts import DEFAULT_TIMEZONE, SESSIONS, parse_datetime

ENV_TIMEZONE = "INVEST_TIMEZONE"
_WEEKDAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")

_MARKET_RULES: dict = data_json("briefing/calendars.json")["markets"]


def _valid_timezone(name: str) -> bool:
    """Return whether ``name`` is a loadable IANA timezone."""
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return False
    return True


def resolve_timezone_details(value: str | None = None) -> dict:
    """Resolve the briefing timezone with an explicit fallback reason when invalid.

    Precedence: explicit ``value``, then ``INVEST_TIMEZONE``, then
    :data:`invest.briefing.contracts.DEFAULT_TIMEZONE`. An invalid name never
    raises; it falls back to the default and reports why.
    """
    requested = value or os.environ.get(ENV_TIMEZONE) or None
    source = "explicit" if value else ("environment" if requested else "default")
    candidate = requested or DEFAULT_TIMEZONE
    if _valid_timezone(candidate):
        return {"timezone": candidate, "requested": requested, "source": source, "valid": True, "fallback": False, "reason": None}
    return {
        "timezone": DEFAULT_TIMEZONE,
        "requested": requested,
        "source": source,
        "valid": False,
        "fallback": True,
        "reason": f"unknown timezone {candidate!r}; fell back to {DEFAULT_TIMEZONE}",
    }


def resolve_timezone(value: str | None = None) -> str:
    """Return the briefing timezone name (see :func:`resolve_timezone_details`)."""
    return str(resolve_timezone_details(value)["timezone"])


def _coerce_datetime(at: datetime | str | date, zone: ZoneInfo) -> datetime:
    """Coerce ``at`` to an aware datetime, interpreting naive values in ``zone``."""
    if isinstance(at, datetime):
        parsed = at if at.tzinfo else at.replace(tzinfo=zone)
        return parsed.astimezone(zone)
    if isinstance(at, date):
        return datetime(at.year, at.month, at.day, tzinfo=zone)
    parsed = parse_datetime(at, default_tz=zone)
    if parsed is None:
        raise ValueError(f"cannot parse datetime value: {at!r}")
    return parsed.astimezone(zone)


def _time_of_day(market: dict, key: str) -> time:
    """Parse an ``HH:MM`` market timetable entry."""
    hours, minutes = str(market[key]).split(":")
    return time(int(hours), int(minutes))


def _combine(market_day: date, moment: time, zone: ZoneInfo) -> datetime:
    """Combine a date and wall time in ``zone`` (DST-correct offset for that date)."""
    return datetime.combine(market_day, moment, tzinfo=zone)


def _day_facts(market: dict, market_day: date) -> dict:
    """Return weekend/holiday/trading facts for one market-local date."""
    holiday_name = (market.get("holidays") or {}).get(market_day.isoformat())
    is_weekend = market_day.weekday() >= 5
    return {
        "is_weekend": is_weekend,
        "holiday_name": holiday_name,
        "is_trading_day": not is_weekend and holiday_name is None,
    }


def _status_at(market: dict, local_dt: datetime, facts: dict) -> str:
    """Classify one market-local instant into the shared market-state vocabulary."""
    if facts["is_weekend"]:
        return "weekend"
    if facts["holiday_name"]:
        return "holiday"
    moment = local_dt.time()
    if _time_of_day(market, "pre_market_start") <= moment < _time_of_day(market, "regular_open"):
        return "pre_market"
    if _time_of_day(market, "regular_open") <= moment < _time_of_day(market, "regular_close"):
        return "regular_hours"
    if _time_of_day(market, "regular_close") <= moment < _time_of_day(market, "after_hours_end"):
        return "after_hours"
    return "closed"


def _next_open(market: dict, from_dt: datetime, zone: ZoneInfo) -> datetime | None:
    """Return the next regular-session open strictly after ``from_dt`` (within 11 days)."""
    for offset in range(11):
        candidate_day = from_dt.date() + timedelta(days=offset)
        if not _day_facts(market, candidate_day)["is_trading_day"]:
            continue
        opening = _combine(candidate_day, _time_of_day(market, "regular_open"), zone)
        if opening > from_dt:
            return opening
    return None


def _market_state(key: str, market: dict, instant: datetime) -> dict:
    """Build the per-market status block for one instant."""
    zone = ZoneInfo(str(market["timezone"]))
    local_dt = instant.astimezone(zone)
    facts = _day_facts(market, local_dt.date())
    status = _status_at(market, local_dt, facts)  # always one of MARKET_STATES by construction
    opening = _next_open(market, local_dt, zone)
    return {
        "status": status,
        "name": market.get("name", key),
        "timezone": str(market["timezone"]),
        "local_time": local_dt.isoformat(),
        "local_date": local_dt.date().isoformat(),
        "is_trading_day": bool(facts["is_trading_day"]),
        "is_weekend": bool(facts["is_weekend"]),
        "holiday_name": facts["holiday_name"],
        "regular_open": _combine(local_dt.date(), _time_of_day(market, "regular_open"), zone).isoformat(),
        "regular_close": _combine(local_dt.date(), _time_of_day(market, "regular_close"), zone).isoformat(),
        "pre_market_start": _combine(local_dt.date(), _time_of_day(market, "pre_market_start"), zone).isoformat(),
        "after_hours_end": _combine(local_dt.date(), _time_of_day(market, "after_hours_end"), zone).isoformat(),
        "next_open": opening.isoformat() if opening else None,
        "_next_open_dt": opening,
    }


def _infer_session(local_dt: datetime, markets: dict) -> str:
    """Infer the briefing session label from the local time and market states."""
    us_status = markets["us"]["status"]
    any_regular = any(row["status"] == "regular_hours" for row in markets.values())
    if us_status == "pre_market" and local_dt.hour >= 13:
        return "pre-us"
    if local_dt.hour < 12:
        return "morning"
    if any_regular:
        return "intraday"
    if local_dt.hour >= 16 or us_status == "after_hours":
        return "close"
    return "close"


def market_session(at: datetime | str, *, timezone_name: str | None = DEFAULT_TIMEZONE, session: str | None = None) -> dict:
    """Describe the local time, inferred/explicit session and per-market status at ``at``.

    ``session`` must be one of :data:`invest.briefing.contracts.SESSIONS`;
    ``None``/``"auto"`` infers it from local time (``morning`` before noon,
    ``pre-us`` while the US is in pre-market during the European afternoon,
    ``intraday`` while any tracked market is in regular hours, otherwise
    ``close``). Invalid explicit sessions raise ``ValueError``.
    """
    if session is not None and session not in SESSIONS:
        raise ValueError(f"unknown briefing session {session!r}; expected one of {SESSIONS}")
    tz_name = resolve_timezone(timezone_name)
    zone = ZoneInfo(tz_name)
    local_dt = _coerce_datetime(at, zone)
    markets_internal = {key: _market_state(key, market, local_dt) for key, market in _MARKET_RULES.items()}
    markets = {key: {field: value for field, value in row.items() if not field.startswith("_")} for key, row in markets_internal.items()}
    label = _infer_session(local_dt, markets) if session in (None, "auto") else str(session)
    local_date = local_dt.date()
    holiday_name = next(
        (row["holiday_name"] for row in markets.values() if row["local_date"] == local_date.isoformat() and row["holiday_name"]),
        None,
    )
    next_open_dts = [row["_next_open_dt"] for row in markets_internal.values() if row["_next_open_dt"] is not None]
    return {
        "local_time": local_dt.isoformat(),
        "local_date": local_date.isoformat(),
        "date": local_date.isoformat(),
        "timezone": tz_name,
        "weekday": local_dt.weekday(),
        "weekday_name": _WEEKDAY_NAMES[local_dt.weekday()],
        "is_weekend": local_dt.weekday() >= 5,
        "is_holiday": holiday_name is not None,
        "holiday_name": holiday_name,
        "is_trading_day": any(row["is_trading_day"] for row in markets.values()),
        "session": label,
        "session_label": label,
        "markets": markets,
        "next_open": min(next_open_dts).isoformat() if next_open_dts else None,
        "basis": (
            "IANA zoneinfo conversions; market hours and holidays from data/briefing/calendars.json "
            "(2025-2028). US DST and European DST start on different weeks, so the transatlantic "
            "offset is 5h during the mismatch weeks and 6h otherwise."
        ),
        "limitations": [
            "Holiday tables cover 2025-2028 only; dates outside that window are treated as ordinary weekdays.",
            "Pre-market/after-hours windows are the configured extended-trading bounds, not venue-specific liquidity guarantees.",
            "Early-close sessions (for example the US day after Thanksgiving) are not modelled.",
        ],
        "input_at": local_dt.astimezone(UTC).isoformat(),
    }


def session_context(at: datetime | str, *, timezone_name: str | None = None, session: str | None = None) -> dict:
    """Return the compact session context consumed by the briefing orchestrator."""
    resolved = resolve_timezone(timezone_name) if timezone_name is None else timezone_name
    full = market_session(at, timezone_name=resolved, session=session)
    return {
        "local_time": full["local_time"],
        "date": full["date"],
        "timezone": full["timezone"],
        "session": full["session"],
        "session_label": full["session_label"],
        "label": full["session_label"],
        "weekday": full["weekday"],
        "weekday_name": full["weekday_name"],
        "is_weekend": full["is_weekend"],
        "is_holiday": full["is_holiday"],
        "holiday_name": full["holiday_name"],
        "is_trading_day": full["is_trading_day"],
        "markets": full["markets"],
        "next_open": full["next_open"],
        "basis": full["basis"],
        "limitations": full["limitations"],
    }


__all__ = [
    "ENV_TIMEZONE",
    "market_session",
    "resolve_timezone",
    "resolve_timezone_details",
    "session_context",
]
