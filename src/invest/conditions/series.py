"""Dated series helpers, freshness and percentile assessments."""

import calendar
import re
from datetime import UTC, date, datetime, timedelta

from .model import percentile_rank, uncertainty_interval

FRESHNESS_MAX_AGE_DAYS = {
    "daily": 10,
    "weekly": 30,
    "monthly": 90,
    "quarterly": 180,
    "annual": 450,
}


def _parse_date(value: str) -> date:
    return date.fromisoformat(value[:10])


def _clean_frequency(frequency: str | None) -> str:
    text = (frequency or "monthly").lower()
    if text.startswith("daily"):
        return "daily"
    if text.startswith("weekly"):
        return "weekly"
    if text.startswith("quarterly"):
        return "quarterly"
    if text.startswith("annual") or text.startswith("yearly"):
        return "annual"
    return "monthly"


def _series_available_at(series: dict) -> datetime | None:
    raw = series.get("available_at") or series.get("last_updated")
    if not raw:
        return None
    text = str(raw).strip()
    if "T" in text or text.endswith("Z"):
        try:
            return datetime.fromisoformat(text).astimezone(UTC)
        except ValueError:
            return None
    normalized = re.sub(r"([+-]\d{2})$", r"\g<1>00", text)
    try:
        return datetime.strptime(normalized, "%Y-%m-%d %H:%M:%S%z").astimezone(UTC)
    except ValueError:
        return None


def period_end(period_date: date, frequency: str | None) -> date:
    """Return the period end date for a monthly/quarterly/daily observation."""
    frequency = _clean_frequency(frequency)
    if frequency == "monthly":
        last_day = calendar.monthrange(period_date.year, period_date.month)[1]
        return date(period_date.year, period_date.month, last_day)
    if frequency == "quarterly":
        month = ((period_date.month - 1) // 3 + 1) * 3
        last_day = calendar.monthrange(period_date.year, month)[1]
        return date(period_date.year, month, last_day)
    if frequency == "annual":
        return date(period_date.year, 12, 31)
    return period_date


def freshness(period_date: date, frequency: str | None, as_of: datetime) -> dict:
    """Assess staleness using frequency-aware maximum age."""
    frequency = _clean_frequency(frequency)
    end = period_end(period_date, frequency)
    age_days = max(0, (as_of.astimezone(UTC).date() - end).days)
    max_age = FRESHNESS_MAX_AGE_DAYS[frequency]
    return {
        "period_end": end.isoformat(),
        "age_days": age_days,
        "max_age_days": max_age,
        "stale": age_days > max_age,
        "rule": f"frequency-aware max age {max_age} days",
    }


def availability_at(observation_date: str, kind: str = "daily_close") -> datetime:
    """Return conservative availability timestamp for date-only observations."""
    parsed = _parse_date(observation_date)
    if kind == "daily_close":
        return datetime.combine(parsed + timedelta(days=1), datetime.min.time(), tzinfo=UTC)
    return datetime.combine(parsed + timedelta(days=1), datetime.min.time(), tzinfo=UTC)


def rows_available_as_of(
    rows: list[dict],
    as_of: datetime,
    *,
    date_field: str = "date",
) -> list[dict]:
    """Filter date-only market rows to those conservatively available at cutoff."""
    cutoff = as_of.astimezone(UTC)
    return [row for row in rows if availability_at(str(row[date_field])) <= cutoff]


def value_on_or_before(dates: list[date], values: list[float], target: date) -> tuple[date, float] | None:
    """Return the latest observation at or before a target date."""
    best = None
    for obs_date, value in zip(dates, values, strict=True):
        if obs_date <= target:
            best = (obs_date, value)
        else:
            break
    return best


def yoy_series(dates: list[date], values: list[float]) -> list[dict]:
    """Compute year-over-year percent changes using matching calendar months."""
    by_month = {d.strftime("%Y-%m"): v for d, v in zip(dates, values, strict=True)}
    result = []
    for obs_date, value in zip(dates, values, strict=True):
        previous_key = f"{obs_date.year - 1:04d}-{obs_date.month:02d}"
        previous = by_month.get(previous_key)
        if previous is not None and previous != 0:
            result.append(
                {
                    "date": obs_date,
                    "value": (value / previous - 1.0) * 100.0,
                    "source_value": value,
                    "previous_year_value": previous,
                }
            )
    return result


def summarize_series(
    series: dict,
    *,
    as_of: datetime,
    mode: str = "level",
    change_days: int = 90,
    min_percentile_sample: int = 60,
    source: dict | None = None,
) -> dict:
    """Summarize a dated series with level, change, percentile and freshness."""
    snapshot_available_at = _series_available_at(series)
    if snapshot_available_at is not None and as_of.astimezone(UTC) < snapshot_available_at:
        return {
            "series_id": series.get("series_id"),
            "title": series.get("title"),
            "status": "not_point_in_time_current_snapshot",
            "reason": (f"current-only FRED snapshot cannot enter a cutoff before its last update {snapshot_available_at.isoformat()}; use ALFRED vintages for historical analysis"),
            "snapshot_available_at": snapshot_available_at.isoformat(),
        }
    dates_raw = series.get("dates", [])
    values = [float(v) for v in series.get("values", [])]
    dates = [_parse_date(d) for d in dates_raw]
    frequency_name = _clean_frequency(series.get("frequency"))
    if frequency_name in ("daily", "weekly"):
        # ``availability_at`` for a date-only close is midnight AFTER the observation, so
        # ``availability_at(d) <= as_of`` is exactly ``d < as_of.date()``; comparing dates
        # directly avoids isoformat()+parse+combine for every row of long histories.
        cutoff_date = as_of.astimezone(UTC).date()
        pairs = [(d, v) for d, v in zip(dates, values, strict=True) if d < cutoff_date]
    else:
        pairs = [(d, v) for d, v in zip(dates, values, strict=True) if d <= as_of.date()]
    if not pairs:
        return {
            "series_id": series.get("series_id"),
            "title": series.get("title"),
            "status": "missing",
            "reason": "no observation available at cutoff",
        }
    dates = [pair[0] for pair in pairs]
    values = [pair[1] for pair in pairs]
    frequency = series.get("frequency")
    if mode == "yoy":
        computed = yoy_series(dates, values)
        if not computed:
            return {
                "series_id": series.get("series_id"),
                "title": series.get("title"),
                "status": "insufficient_history",
                "reason": "no matching prior-year observation",
            }
        dates = [item["date"] for item in computed]
        values = [float(item["value"]) for item in computed]
        unit = "% yoy"
    else:
        unit = series.get("units")
    latest_date = dates[-1]
    latest = values[-1]
    previous_date = dates[-2] if len(values) > 1 else None
    previous = values[-2] if len(values) > 1 else None
    if mode == "level" and _clean_frequency(frequency) in ("daily", "weekly"):
        target = latest_date - timedelta(days=change_days)
        base = value_on_or_before(dates, values, target)
        if base is not None:
            previous_date, previous = base
            change_basis = f"{change_days}d"
        else:
            change_basis = "1 observation"
    else:
        change_basis = "1 observation"
    change = latest - previous if previous is not None else None
    percentile = percentile_rank(values, latest) if len(values) >= min_percentile_sample else None
    fresh = freshness(latest_date, frequency, as_of)
    result = {
        "series_id": series.get("series_id"),
        "title": series.get("title"),
        "unit": unit,
        "status": "available",
        "value": latest,
        "date": latest_date.isoformat(),
        "previous_value": previous,
        "previous_date": previous_date.isoformat() if previous_date else None,
        "change": change,
        "change_basis": change_basis,
        "last_three": [{"date": d.isoformat(), "value": v} for d, v in zip(dates[-3:], values[-3:], strict=True)],
        "percentile": percentile,
        "percentile_sufficient": percentile is not None,
        "sample_size": len(values),
        "min_percentile_sample": min_percentile_sample,
        "percentile_note": ("percentile computed from available history" if percentile is not None else f"insufficient sample ({len(values)} < {min_percentile_sample}); percentile omitted"),
        "history_start": dates[0].isoformat(),
        "freshness": fresh,
        "stale": fresh["stale"],
        "last_updated": series.get("last_updated"),
        "uncertainty": uncertainty_interval(values[-min(len(values), 252) :]),
        "source": source or {},
    }
    return result


def stress_band(percentile: float | None, *, invert: bool = False) -> str:
    """Map a percentile to an observable stress band without probabilities."""
    if percentile is None:
        return "insufficient_sample"
    value = 1.0 - percentile if invert else percentile
    if value >= 0.9:
        return "high"
    if value >= 0.75:
        return "elevated"
    if value <= 0.25:
        return "low"
    return "normal"


def fx_value_on_or_before(dates: list[date], values: list[float], target: date) -> float | None:
    """Return the latest FX value at or before a target date."""
    found = None
    for fx_date, value in zip(dates, values, strict=True):
        if fx_date <= target:
            found = value
        else:
            break
    return found


def eur_adjusted_returns(
    returns_by_window: dict,
    windows: dict,
    dates: list[date],
    fx_dates: list[date],
    fx_values: list[float],
) -> dict:
    """Convert USD-proxy returns to EUR returns using dated EURUSD observations."""
    eur_returns = {}
    for key, sessions in windows.items():
        usd_return = returns_by_window.get(key)
        if usd_return is None or len(dates) <= sessions:
            eur_returns[key] = None
            continue
        start_fx = fx_value_on_or_before(fx_dates, fx_values, dates[-sessions - 1])
        end_fx = fx_value_on_or_before(fx_dates, fx_values, dates[-1])
        eur_returns[key] = (1.0 + usd_return) * start_fx / end_fx - 1.0 if start_fx and end_fx else None
    return eur_returns
