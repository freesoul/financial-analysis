# pylint: disable=too-many-lines
"""Guidance-blind independent operating forecast from historical operating evidence.

This module never accepts management guidance, analyst estimates, market-implied forecasts or
existing guidance-influenced forecast assumptions. It consumes only point-in-time historical
operating observations, reported financial history and shared economic identities/constraints.
Outputs are frozen before any guidance reconciliation.

Supported economic mechanisms (generic, selected from available evidence, no ticker branching):
- membership/subscriber base x derived revenue per member/unit;
- units shipped x realized price (derived from reported revenue / units);
- airline capacity x load factor x yield with an explicit residual for non-passenger revenue;
- component/product-line revenue trends with explicit residual;
- single operating-KPI trend linked to revenue only when an economic-link definition is stated.

Where an identity is not exact, explained historical share, unexplained residual and reliability are
explicit. Damped mean-reverting growth/margin paths preserve uncertainty; unsupported forecasts are
refused.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import math
import re
import statistics
from datetime import date
from pathlib import Path
from typing import Any

from .cutoffs import resolve_analytical_cutoff

SCHEMA = "independent_operating_forecast_v1"


def _fingerprint(payload: Any) -> str:
    text = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _damped_growth_path(observed: list[float], horizon: int) -> list[float]:
    """Damped, mean-reverting growth path with explicit economic constraints.

    The central tendency is the median observed growth (robust to a single boom/bust quarter), with a
    conservative weight on the latest observation, a dispersion clamp, and exponential convergence
    toward a modest medium-term rate (half the median, bounded to [-2%, +6%]). This prevents
    extrapolating an unusually high cyclical/rebound growth rate across the entire horizon.
    """
    if not observed:
        return []
    cleaned = [max(-0.65, min(0.75, float(value))) for value in observed if math.isfinite(float(value))]
    if not cleaned:
        return []
    anchor = statistics.median(cleaned)
    # Robust central trend: use the median rather than a single latest rebound/bust; this is
    # less sensitive to one unusual quarter and avoids extrapolating high cyclical growth.
    start = anchor
    long_run = min(0.06, max(-0.02, anchor * 0.5))
    if len(cleaned) == 1:
        start = anchor * 0.75
    path: list[float] = []
    for offset in range(horizon):
        value = long_run + (start - long_run) * (0.55**offset)
        path.append(round(float(value), 10))
    return path


def _damped_level_path(observed: list[float], horizon: int, *, max_drift: float = 0.05) -> list[float]:
    if not observed:
        return []
    cleaned = [float(value) for value in observed if math.isfinite(float(value))]
    if not cleaned:
        return []
    anchor = statistics.median(cleaned)
    latest = cleaned[-1]
    low_bound = min(cleaned) - max_drift
    high_bound = max(cleaned) + max_drift
    path: list[float] = []
    for offset in range(horizon):
        value = anchor + (latest - anchor) * (0.5 ** (offset + 1))
        path.append(round(min(max(value, low_bound), high_bound), 10))
    return path


def _parse_date(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _series_for(
    history_data: dict,
    metric: str,
    *,
    period_kind: str | None = None,
    definition_contains: str | None = None,
    exclude_definition: str | None = None,
    unit: str | None = None,
    accounting_basis: str = "reported",
    where=None,
) -> list[dict]:
    candidates = []
    for series in history_data.get("series") or []:
        if series.get("canonical_metric") != metric:
            continue
        if period_kind and series.get("period_kind") != period_kind:
            continue
        if unit and series.get("unit") != unit:
            continue
        if (series.get("accounting_basis") or "reported") != accounting_basis:
            continue
        definition = str(series.get("definition") or "")
        if definition_contains and definition_contains.lower() not in definition.lower():
            continue
        if exclude_definition and exclude_definition.lower() in definition.lower():
            continue
        if where is not None and not where(series):
            continue
        if int(series.get("observation_count") or 0) >= 2:
            candidates.append(series)
    # Prefer explicit total/consolidated definitions when several series share a canonical metric.
    # Count and definition remain tie-breakers so the selection is deterministic.
    candidates.sort(
        key=lambda row: (
            any(token in str(row.get("definition") or "").lower() for token in ("total", "consolidated")),
            int(row.get("observation_count") or 0),
            str(row.get("definition") or ""),
        ),
        reverse=True,
    )
    return candidates


def _growth_observations(series: dict) -> list[float]:
    observations = series.get("observations") or []
    points = []
    for obs in observations:
        end = _parse_date(obs.get("period_end"))
        value = obs.get("value")
        if end is None or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or value <= 0:
            continue
        points.append((end, float(value)))
    points.sort()
    kind = series.get("period_kind")
    growths: list[float] = []
    if kind == "quarter":
        for end, value in points:
            for prior_end, prior_value in points:
                delta = (end - prior_end).days
                if 345 <= delta <= 385 and prior_value > 0:
                    growths.append(value / prior_value - 1.0)
                    break
    elif kind == "annual":
        unique = dict(points)
        ordered = sorted(unique.items())
        for (prev_end, prev_value), (curr_end, curr_value) in itertools.pairwise(ordered):
            if 330 <= (curr_end - prev_end).days <= 400 and prev_value > 0:
                growths.append(curr_value / prev_value - 1.0)
    return growths


def _align_level_series(a: dict, b: dict) -> list[tuple[str, float, float]]:
    map_a = {str(obs.get("period_end")): obs.get("value") for obs in a.get("observations") or []}
    map_b = {str(obs.get("period_end")): obs.get("value") for obs in b.get("observations") or []}
    aligned = []
    for period in sorted(set(map_a) & set(map_b)):
        va, vb = map_a[period], map_b[period]
        if isinstance(va, (int, float)) and isinstance(vb, (int, float)) and va is not None and vb not in (None, 0):
            aligned.append((period, float(va), float(vb)))
    return aligned


def _factor_growths(series: dict, kind: str) -> dict[str, float]:
    """Return {current_period: yoy growth} using exact matching prior-year periods."""
    points = []
    for obs in series.get("observations") or []:
        end = _parse_date(obs.get("period_end"))
        value = obs.get("value")
        if end and isinstance(value, (int, float)) and math.isfinite(float(value)) and float(value) != 0:
            points.append((end, float(value)))
    points.sort()
    out: dict[str, float] = {}
    for end, value in points:
        for prior_end, prior_value in points:
            delta = (end - prior_end).days
            if kind == "quarter" and 345 <= delta <= 385 and prior_value > 0:
                out[end.isoformat()] = value / prior_value - 1.0
                break
            if kind == "annual" and 330 <= delta <= 400 and prior_value > 0:
                out[end.isoformat()] = value / prior_value - 1.0
                break
    return out


def _combined_factor_growths(series_a: dict, series_b: dict, kind: str) -> list[float]:
    ga = _factor_growths(series_a, kind)
    gb = _factor_growths(series_b, kind)
    combined = []
    for period in sorted(set(ga) & set(gb)):
        combined.append((1.0 + ga[period]) * (1.0 + gb[period]) - 1.0)
    return combined


def _base_financials(document: dict, cutoff_date: date) -> tuple[int | None, float | None, str | None, dict | None]:
    """Resolve the reported base period/revenue that immediately precedes forecast year 1.

    Prefers the actuals anchor used by the financial package (TTM bridge, preliminary annual or latest
    annual filing) so annual guidance already partly represented in a TTM baseline is never applied as
    if it were a full next-year growth rate.
    """
    fp = document.get("financial_package") or {}
    ci = fp.get("company_inputs") or {}
    fdq = fp.get("financial_data_quality") or {}
    actuals = ci.get("actuals") or {}
    revenue = actuals.get("revenue")
    currency = fp.get("reporting_currency") or (document.get("identity") or {}).get("reporting_currency")
    if isinstance(revenue, (int, float)) and revenue > 0:
        anchor = str(fdq.get("anchor_basis") or "")
        interim = fdq.get("interim_reconciliation") or {}
        ttm = interim.get("ttm") if isinstance(interim.get("ttm"), dict) else {}
        ttm_revenue = ttm.get("revenue_m")
        ttm_end = _parse_date(ttm.get("period_end"))
        if (
            "ttm" in anchor.lower()
            and ttm_end is not None
            and ttm_end <= cutoff_date
            and isinstance(ttm_revenue, (int, float))
            and math.isclose(float(ttm_revenue), float(revenue), rel_tol=0.01, abs_tol=1.0)
        ):
            return (
                ttm_end.year,
                float(revenue),
                currency,
                {
                    "period_end": ttm_end.isoformat(),
                    "period_kind": "ttm",
                    "source": "ttm actuals bridge",
                    "anchor_basis": anchor,
                },
            )
        history = ci.get("history") or []
        for row in reversed(history):
            metrics = row.get("metrics") if isinstance(row, dict) and isinstance(row.get("metrics"), dict) else {}
            row_rev = metrics.get("revenue")
            row_end = _parse_date(row.get("period_end"))
            if row_end is not None and row_end <= cutoff_date and isinstance(row_rev, (int, float)) and math.isclose(float(row_rev), float(revenue), rel_tol=0.01, abs_tol=1.0):
                return (
                    row_end.year,
                    float(revenue),
                    currency,
                    {
                        "period_end": row_end.isoformat(),
                        "period_kind": "preliminary_annual" if row.get("preliminary") else "annual",
                        "source": "reported actuals matched to financial history period",
                        "anchor_basis": anchor,
                    },
                )
        filing = ci.get("annual_filing") or fdq.get("annual_filing") or {}
        filing_end = _parse_date(filing.get("report_date"))
        if filing_end is not None and filing_end <= cutoff_date:
            return (
                filing_end.year,
                float(revenue),
                currency,
                {
                    "period_end": filing_end.isoformat(),
                    "period_kind": "annual",
                    "source": "latest annual filing actuals",
                    "anchor_basis": anchor,
                },
            )
    history = ci.get("history") or []
    best = None
    for row in history:
        if not isinstance(row, dict):
            continue
        metrics = row.get("metrics") if isinstance(row.get("metrics"), dict) else {}
        revenue = metrics.get("revenue")
        end = _parse_date(row.get("period_end"))
        if end is None or end > cutoff_date or not isinstance(revenue, (int, float)) or revenue <= 0:
            continue
        if best is None or end > best[0]:
            best = (end, float(revenue), row)
    if best is None:
        return None, None, None, None
    end, revenue, row = best
    return (
        end.year,
        revenue,
        currency,
        {
            "period_end": end.isoformat(),
            "period_kind": "annual",
            "source": "reported financial history",
            "preliminary": bool(row.get("preliminary")),
        },
    )


def _base_revenue_from_profile(document: dict, cutoff_date: date) -> tuple[int | None, float | None, str | None, dict | None]:
    """Fallback only where the frozen financial package has a TTM/annual revenue without history rows."""
    profile = document.get("profile") or {}
    actuals = profile.get("actuals") or {}
    revenue = actuals.get("revenue")
    if not isinstance(revenue, (int, float)) or revenue <= 0:
        return None, None, None, None
    fp = document.get("financial_package") or {}
    ci = fp.get("company_inputs") or {}
    filing = ci.get("annual_filing") or (fp.get("financial_data_quality") or {}).get("annual_filing") or {}
    end = _parse_date(filing.get("report_date")) or _parse_date(actuals.get("period_end"))
    if end is None or end > cutoff_date:
        return None, None, None, None
    currency = fp.get("reporting_currency") or (document.get("identity") or {}).get("reporting_currency")
    return end.year, float(revenue), currency, {"period_end": end.isoformat(), "source": "frozen profile actuals matched to annual filing report date"}


def _series_points(series: dict, cutoff_date: date | None = None):
    points = []
    for obs in series.get("observations") or []:
        end = _parse_date(obs.get("period_end"))
        value = obs.get("value")
        publication = _parse_date(obs.get("available_at") or obs.get("published_at"))
        if end is None or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            continue
        if cutoff_date is not None:
            if end > cutoff_date:
                continue
            # Point-in-time integrity: a period that ended before the cutoff but was published after
            # it was not available to the analyst at the cutoff.
            if publication is not None and publication > cutoff_date:
                continue
        points.append((end, float(value), publication))
    points.sort(key=lambda row: row[0])
    return points


def _point_in_time_history(history_data: dict, cutoff_date: date) -> dict:
    """Return a history view containing only observations available at the analytical cutoff."""
    filtered_series = []
    for series in history_data.get("series") or []:
        points = _series_points(series, cutoff_date)
        allowed = {(period.isoformat(), value) for period, value, _publication in points}
        observations = []
        for obs in series.get("observations") or []:
            end = _parse_date(obs.get("period_end"))
            value = obs.get("value")
            if end is None or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
                continue
            if (end.isoformat(), float(value)) in allowed:
                observations.append(dict(obs))
        if not observations:
            continue
        updated = dict(series)
        updated["observations"] = observations
        updated["periods"] = [row["period_end"] for row in observations]
        updated["values"] = [row["value"] for row in observations]
        updated["observation_count"] = len(observations)
        updated["comparable"] = len(observations) >= 2
        filtered_series.append(updated)
    filtered_periods = {row["period_end"] for series in filtered_series for row in series["observations"]}
    return {
        **history_data,
        "series": filtered_series,
        "observations": [row for series in filtered_series for row in series["observations"]],
        "conflicts": [row for row in history_data.get("conflicts") or [] if str(row.get("period_end")) in filtered_periods],
    }


def _reporting_frequency(series: dict, points) -> tuple[float, str]:
    gaps = [max(1, (b[0] - a[0]).days) for a, b in itertools.pairwise(points)]
    if gaps:
        median_gap = statistics.median(gaps)
        anchors = ((30.0, "monthly"), (91.0, "quarterly"), (182.0, "semiannual"), (365.0, "annual"))
        nearest = min(anchors, key=lambda pair: abs(median_gap - pair[0]))
        if abs(median_gap - nearest[0]) <= max(12.0, nearest[0] * 0.25):
            return nearest[0], nearest[1]
    mapping = {"month": (30.0, "monthly"), "quarter": (91.0, "quarterly"), "annual": (365.0, "annual"), "ytd": (365.0, "annual")}
    return mapping.get(str(series.get("period_kind") or ""), (365.0, "unknown"))


def _series_freshness(
    series: dict,
    cutoff_date: date,
    *,
    definition_changed: bool = False,
    replacement_indicator: str | None = None,
) -> dict:
    points = _series_points(series, cutoff_date)
    if not points:
        return {
            "freshness_status": "unavailable",
            "latest_observation_period": None,
            "latest_publication_date": None,
            "observation_age_days": None,
            "publication_age_days": None,
            "expected_reporting_frequency": "unknown",
            "expected_frequency_days": None,
            "expected_next_disclosure": None,
            "missed_disclosure_cycles": None,
            "definition_changed": definition_changed,
            "replacement_indicator": replacement_indicator,
            "sample_observations": 0,
        }
    frequency_days, frequency_label = _reporting_frequency(series, points)
    latest_period = points[-1][0]
    publications = [row[2] for row in points if row[2] is not None]
    latest_publication = max(publications) if publications else None
    observation_age = (cutoff_date - latest_period).days
    publication_age = (cutoff_date - latest_publication).days if latest_publication else None
    expected_next = latest_period.fromordinal(latest_period.toordinal() + round(frequency_days))
    missed = int((cutoff_date - expected_next).days // frequency_days) + 1 if cutoff_date > expected_next else 0
    if definition_changed:
        status = "definition_changed"
    elif len(points) < 2:
        status = "insufficient_history"
    elif missed == 0:
        status = "current"
    elif missed == 1:
        status = "delayed"
    elif missed <= 3:
        status = "stale"
    else:
        status = "discontinued"
    return {
        "freshness_status": status,
        "latest_observation_period": latest_period.isoformat(),
        "latest_publication_date": latest_publication.isoformat() if latest_publication else None,
        "observation_age_days": observation_age,
        "publication_age_days": publication_age,
        "expected_reporting_frequency": frequency_label,
        "expected_frequency_days": frequency_days,
        "expected_next_disclosure": expected_next.isoformat(),
        "missed_disclosure_cycles": missed,
        "definition_changed": definition_changed,
        "replacement_indicator": replacement_indicator,
        "sample_observations": len(points),
    }


_FRESHNESS_RANK = {
    "current": 0,
    "delayed": 1,
    "stale": 2,
    "insufficient_history": 3,
    "definition_changed": 4,
    "discontinued": 5,
    "unavailable": 6,
}


def _worst_freshness(statuses: list[str]) -> str:
    return max(statuses, key=lambda status: _FRESHNESS_RANK.get(status, 6)) if statuses else "unavailable"


def _effective_factor_freshness(factors: list[dict]) -> str:
    statuses = []
    for factor in factors:
        statuses.append(factor.get("joint_freshness_status") or factor.get("freshness_status"))
    return _worst_freshness([status for status in statuses if status])


def _definition_changed_for(history_data: dict, metric: str, series: dict) -> bool:
    observation_values: dict[str, float] = {}
    for obs in series.get("observations") or []:
        period = str(obs.get("period_end") or "")
        value = obs.get("value")
        if period and isinstance(value, (int, float)) and math.isfinite(float(value)):
            observation_values[period] = float(value)
    for conflict in history_data.get("conflicts") or []:
        if conflict.get("canonical_metric") != metric:
            continue
        period = str(conflict.get("period_end"))
        value = observation_values.get(period)
        if value is None:
            continue
        # A conflict only invalidates this series when the surviving value belongs to the
        # superseded side (or is genuinely ambiguous). The acquisition layer records resolved
        # conflicts where the earlier observation was superseded by a later/authoritative value;
        # the series carrying the restated value remains a valid, comparable series.
        existing = conflict.get("existing_value")
        restated = conflict.get("restated_value")
        resolution = str(conflict.get("resolution") or "").lower()
        retained = conflict.get("retained_value")
        if isinstance(retained, (int, float)) and math.isclose(float(retained), value, rel_tol=1e-6, abs_tol=0.01):  # noqa: SIM102
            # The acquisition layer explicitly retained this series' value for the period
            # (later publication, or primary statement within the same filing); the
            # conflicting observation was superseded and does not restate this series.
            if not (
                isinstance(existing, (int, float))
                and isinstance(restated, (int, float))
                and math.isclose(float(existing), float(retained), rel_tol=1e-6, abs_tol=0.01)
                and math.isclose(float(restated), float(retained), rel_tol=1e-6, abs_tol=0.01)
                and not math.isclose(float(existing), float(restated), rel_tol=1e-6, abs_tol=0.01)
            ):
                continue
        if isinstance(existing, (int, float)) and isinstance(restated, (int, float)):
            if math.isclose(float(existing), float(restated), rel_tol=1e-6, abs_tol=0.01):
                continue
            resolved_to_restated = "superseded" in resolution
            if resolved_to_restated and math.isclose(float(restated), value, rel_tol=1e-6, abs_tol=0.01):
                continue
        conflict_values = [existing, restated]
        if any(isinstance(item, (int, float)) and math.isclose(float(item), value, rel_tol=1e-6, abs_tol=0.01) for item in conflict_values):
            return True
    return any(str(obs.get("supersession_status") or "") in {"superseded_by_later_filing", "restated"} for obs in series.get("observations") or [])


def _replacement_indicator_for(history_data: dict, metric: str, latest_period: str | None) -> str | None:
    replacement_metrics = {
        "memberships": ("subscribers", "paid_subscribers", "subscriptions", "paying_accounts", "active_members"),
        "units_sold": ("installations", "system_shipments"),
        "occupancy": ("leased_area_occupancy",),
    }.get(metric, ())
    for series in history_data.get("series") or []:
        candidate_metric = series.get("canonical_metric")
        if candidate_metric not in replacement_metrics:
            continue
        points = _series_points(series)
        if points and latest_period and points[-1][0].isoformat() > latest_period:
            return str(candidate_metric)
    return None


def _factor_record(
    series: dict,
    *,
    cutoff_date: date,
    history_data: dict,
    factor_role: str,
    essential: bool,
    derived_from: str | None = None,
    latest_joint_period: str | None = None,
) -> dict:
    metric = str(series.get("canonical_metric") or "")
    definition_changed = _definition_changed_for(history_data, metric, series)
    freshness = _series_freshness(series, cutoff_date, definition_changed=definition_changed)
    replacement = _replacement_indicator_for(history_data, metric, freshness.get("latest_observation_period")) if freshness.get("freshness_status") in {"stale", "discontinued"} else None
    freshness["replacement_indicator"] = replacement
    joint_freshness = freshness
    if latest_joint_period is not None:
        cutoff_joint = _parse_date(latest_joint_period)
        if cutoff_joint is not None:
            joint_series = {
                **series,
                "observations": [obs for obs in series.get("observations") or [] if (_parse_date(obs.get("period_end")) or date.max) <= cutoff_joint],
            }
            joint_freshness = _series_freshness(joint_series, cutoff_date, definition_changed=definition_changed)
            joint_replacement = (
                _replacement_indicator_for(history_data, metric, joint_freshness.get("latest_observation_period")) if joint_freshness.get("freshness_status") in {"stale", "discontinued"} else None
            )
            joint_freshness["replacement_indicator"] = joint_replacement
    return {
        "factor": metric,
        "definition": series.get("definition"),
        "period_kind": series.get("period_kind"),
        "unit": series.get("unit"),
        "factor_role": factor_role,
        "derived": derived_from is not None,
        "derived_from": derived_from,
        "essential": essential,
        "latest_joint_comparable_period": latest_joint_period,
        "joint_freshness_status": joint_freshness.get("freshness_status"),
        "joint_observation_age_days": joint_freshness.get("observation_age_days"),
        "joint_missed_disclosure_cycles": joint_freshness.get("missed_disclosure_cycles"),
        **freshness,
    }


def _derived_series(
    base_series: dict,
    values_by_period: dict[str, float],
    *,
    metric: str,
    definition: str,
    unit: str | None = None,
) -> dict:
    publication_by_period = {}
    for obs in base_series.get("observations") or []:
        period = str(obs.get("period_end"))
        publication_by_period[period] = obs.get("available_at") or obs.get("published_at")
    observations = [
        {
            "period_end": period,
            "period_kind": base_series.get("period_kind"),
            "value": value,
            "available_at": publication_by_period.get(period),
            "published_at": publication_by_period.get(period),
            "evidence_id": f"DERIVED_{metric}_{period}",
        }
        for period, value in sorted(values_by_period.items())
    ]
    return {
        "canonical_metric": metric,
        "period_kind": base_series.get("period_kind"),
        "unit": unit or base_series.get("unit"),
        "currency": base_series.get("currency"),
        "accounting_basis": base_series.get("accounting_basis") or "reported",
        "definition": definition,
        "observation_count": len(observations),
        "periods": [obs["period_end"] for obs in observations],
        "values": [obs["value"] for obs in observations],
        "observations": observations,
        "comparable": len(observations) >= 2,
        "evidence_ids": [obs["evidence_id"] for obs in observations],
    }


def _factor_forecast_path(series: dict, _kind: str, horizon: int, *, factor: str) -> tuple[list[float], list[float], str]:
    points = _series_points(series)
    values = [(period, value) for period, value, _pub in points]
    if factor == "load_factor":
        observed_levels = [value for _period, value in values]
        if not observed_levels:
            return [], [], "insufficient_history"
        anchor = statistics.median(observed_levels)
        latest = observed_levels[-1]
        levels = [min(1.0, max(0.0, anchor + (latest - anchor) * (0.5 ** (offset + 1)))) for offset in range(horizon)]
        growths = []
        previous = latest
        for level in levels:
            growths.append(level / previous - 1.0 if previous else 0.0)
            previous = level
        return levels, growths, "damped_bounded_level_trend"
    growths = _growth_observations(series)
    path = _damped_growth_path(growths, horizon)
    return [], path, "damped_factor_growth_trend"


def _build_candidate(  # pylint: disable=too-many-arguments
    name: str,
    description: str,
    _horizon: int,
    *,
    revenue_growth: list[float],
    observed_growth_rates: list[float],
    explained_share: float,
    residual_share: float,
    independently_forecast_revenue_share: float,
    observation_count: int,
    series_used: list[dict],
    factor_freshness: list[dict],
    identity_formula: str,
    economic_perimeter: str,
    independent_observations: list[dict],
    derived_observations: list[dict],
    historical_reconciliation: dict,
    unresolved_differences: list[str],
    limitations: list[str],
    forecast_classification: str,
    forecast_method_reliability: str,
    scope_reliability: str,
    historical_sample_quality: str,
    latest_joint_comparable_period: str | None,
    effective_forecast_evidence_freshness: str,
    evidence_ids: list[str],
    extra: dict | None = None,
) -> dict:
    growth_path = list(revenue_growth)
    volatility = statistics.pstdev(observed_growth_rates) if len(observed_growth_rates) >= 2 else abs(observed_growth_rates[0]) * 0.25 if observed_growth_rates else 0.05
    uncertainty_band = max(0.02, min(0.15, volatility))
    # Confidence is the combined assessment of sample, freshness, scope and method; long history alone
    # can never produce high confidence when an essential factor is stale/discontinued or derived-only.
    if effective_forecast_evidence_freshness in {"stale", "discontinued", "definition_changed", "unavailable"}:
        confidence = "low"
    elif effective_forecast_evidence_freshness == "current" and historical_sample_quality == "high" and scope_reliability == "high" and forecast_method_reliability == "high":
        confidence = "high"
    elif effective_forecast_evidence_freshness in {"current", "delayed"} and (
        historical_sample_quality in {"high", "medium"} and scope_reliability in {"high", "medium"} and forecast_method_reliability in {"high", "medium"}
    ):
        confidence = "medium"
    else:
        confidence = "low"
    if forecast_classification == "historical_revenue_trend":
        confidence = "low"
    return {
        "basis_kind": name,
        "forecast_classification": forecast_classification,
        "is_independent_operating_forecast": forecast_classification in {"independently_forecast_factor", "conditional_operating_forecast"},
        "mechanism": description,
        "identity_formula": identity_formula,
        "economic_perimeter": economic_perimeter,
        "revenue_growth": growth_path,
        "observed_growth_rates": [round(value, 6) for value in observed_growth_rates],
        "growth_observation_count": len(observed_growth_rates),
        "explained_share_history": round(explained_share, 4),
        "historical_explained_revenue_share": round(explained_share, 4),
        "independently_forecast_revenue_share": round(independently_forecast_revenue_share, 4),
        "assumed_or_residual_revenue_share": round(residual_share, 4),
        "unexplained_residual_share": round(residual_share, 4),
        "observation_count": observation_count,
        "series_used": [
            {
                "canonical_metric": row.get("canonical_metric"),
                "definition": row.get("definition"),
                "period_kind": row.get("period_kind"),
                "unit": row.get("unit"),
                "observation_count": row.get("observation_count"),
                "periods": row.get("periods"),
            }
            for row in series_used
        ],
        "factor_freshness": factor_freshness,
        "latest_joint_comparable_period": latest_joint_comparable_period,
        "effective_forecast_evidence_freshness": effective_forecast_evidence_freshness,
        "observations": {"independent": independent_observations, "derived": derived_observations},
        "historical_reconciliation": historical_reconciliation,
        "unresolved_differences": unresolved_differences,
        "source_evidence": sorted(set(evidence_ids)),
        "confidence": confidence,
        "historical_sample_quality": historical_sample_quality,
        "scope_reliability": scope_reliability,
        "forecast_method_reliability": forecast_method_reliability,
        "reliability": {
            "historical_sample_quality": historical_sample_quality,
            "freshness": effective_forecast_evidence_freshness,
            "scope_reliability": scope_reliability,
            "forecast_method_reliability": forecast_method_reliability,
            "forecast_confidence": confidence,
            "guidance_used": False,
            "analyst_or_market_forecast_used": False,
        },
        "limitations": limitations,
        "evidence_ids": sorted(set(evidence_ids)),
        "uncertainty": {
            "revenue_growth_low": [round(value - uncertainty_band, 6) for value in growth_path],
            "revenue_growth_high": [round(value + uncertainty_band, 6) for value in growth_path],
            "method": "damped forecast with +/- one observed-growth standard deviation band; low confidence where freshness/scope/sample are weak",
        },
        **(extra or {}),
    }


def _sample_quality(count: int, kind: str) -> str:
    if kind == "quarter":
        return "high" if count >= 12 else "medium" if count >= 8 else "low"
    return "high" if count >= 4 else "medium" if count >= 3 else "low"


def _factor_eligible_for_independent_forecast(factor: dict) -> bool:
    if not factor.get("essential"):
        return True
    statuses = [
        factor.get("freshness_status"),
        factor.get("joint_freshness_status"),
    ]
    return all(status in {"current", "delayed"} for status in statuses if status)


def _candidate_memberships_arpu(  # pylint: disable=too-many-locals,too-many-nested-blocks,too-many-branches,too-many-statements
    history_data: dict, _base_revenue: float, horizon: int, cutoff_date: date, diagnostics: list[str]
) -> dict | None:
    reconstruction_candidate: dict | None = None
    for kind, minimum in (("quarter", 6), ("annual", 2)):
        members = _series_for(history_data, "memberships", period_kind=kind, unit="millions", definition_contains="global")
        if not members:
            members = _series_for(history_data, "memberships", period_kind=kind, unit="millions", definition_contains="paid")
        revenues = _series_for(history_data, "revenue", period_kind=kind, unit="m", exclude_definition="adjusted")
        subscription_revenues = _series_for(history_data, "subscription_revenue", period_kind=kind, unit="m", exclude_definition="adjusted")
        arpu_series = _series_for(history_data, "arpu", period_kind=kind, unit="currency_per_unit", accounting_basis="reported", exclude_definition="derived")
        for member_series in members:
            raw_member_freshness = _factor_record(
                member_series,
                cutoff_date=cutoff_date,
                history_data=history_data,
                factor_role="independently_observed_factor",
                essential=True,
                latest_joint_period=None,
            )
            if not _factor_eligible_for_independent_forecast(raw_member_freshness):
                diagnostic = (
                    f"memberships identity not used: essential factor freshness is {raw_member_freshness['freshness_status']} "
                    f"(latest period {raw_member_freshness['latest_observation_period']}, age {raw_member_freshness['observation_age_days']}d, "
                    f"missed cycles {raw_member_freshness['missed_disclosure_cycles']}, replacement {raw_member_freshness.get('replacement_indicator')}); "
                    "a derived ARPU from revenue/memberships is circular without independent monetization evidence"
                )
                if diagnostic not in diagnostics:
                    diagnostics.append(diagnostic)
                continue
            for revenue_series in revenues:
                aligned = _align_level_series(member_series, revenue_series)
                if len(aligned) < minimum:
                    continue
                periods = [period for period, _m, _r in aligned]
                latest_joint = periods[-1]
                member_freshness = _factor_record(
                    member_series,
                    cutoff_date=cutoff_date,
                    history_data=history_data,
                    factor_role="independently_observed_factor",
                    essential=True,
                    latest_joint_period=latest_joint,
                )
                if not _factor_eligible_for_independent_forecast(member_freshness):
                    diagnostic = (
                        f"memberships identity not used: essential factor freshness is {member_freshness['freshness_status']} "
                        f"(latest period {member_freshness['latest_observation_period']}, age {member_freshness['observation_age_days']}d, "
                        f"missed cycles {member_freshness['missed_disclosure_cycles']}, replacement {member_freshness.get('replacement_indicator')}); "
                        "a derived ARPU from revenue/memberships is circular without independent monetization evidence"
                    )
                    if diagnostic not in diagnostics:
                        diagnostics.append(diagnostic)
                    continue
                # Average memberships (documented estimate from opening/closing stock when only stocks are reported).
                stock_map = {period: float(m) for period, m, _rev in aligned}
                ordered_periods = sorted(stock_map)
                average_members = {}
                for index, period in enumerate(ordered_periods):
                    previous = stock_map[ordered_periods[index - 1]] if index > 0 else None
                    average_members[period] = (previous + stock_map[period]) / 2.0 if previous is not None else stock_map[period]
                subscription_perimeter = None
                for candidate in subscription_revenues:
                    candidate_map = {str(obs.get("period_end")): obs.get("value") for obs in candidate.get("observations") or []}
                    if sum(1 for period in ordered_periods if period in candidate_map and isinstance(candidate_map[period], (int, float))) >= minimum:
                        subscription_perimeter = candidate
                        break
                perimeter_series = subscription_perimeter or revenue_series
                perimeter_map = {str(obs.get("period_end")): obs.get("value") for obs in perimeter_series.get("observations") or []}
                perimeter_label = "reported subscription revenue" if subscription_perimeter else "consolidated revenue (broader monetization proxy including non-subscription/advertising revenue)"
                common_periods = [
                    period for period in ordered_periods if period in perimeter_map and isinstance(perimeter_map[period], (int, float)) and average_members[period] > 0 and perimeter_map[period] > 0
                ]
                if len(common_periods) < minimum:
                    continue
                # Independently observed ARPU must align with memberships and reconcile to the chosen
                # revenue perimeter. A derived ARPU (=revenue/memberships) is algebraically circular.
                aligned_arpu_candidates: list[tuple[dict, dict[str, float], float]] = []
                seen_arpu_signatures: set[tuple] = set()
                for candidate in arpu_series:
                    definition = str(candidate.get("definition") or "").lower()
                    if any(token in definition for token in ("derived", "calculated", "estimated", "implied")):
                        continue
                    arpu_map = {str(obs.get("period_end")): obs.get("value") for obs in candidate.get("observations") or []}
                    overlap = [period for period in common_periods if isinstance(arpu_map.get(period), (int, float)) and arpu_map[period] > 0]
                    if len(overlap) < minimum:
                        continue
                    explained = statistics.median(average_members[period] * float(arpu_map[period]) / float(perimeter_map[period]) for period in overlap if float(perimeter_map[period]) > 0)
                    if not 0.75 <= explained <= 1.05:
                        continue
                    signature = (
                        str(candidate.get("definition")),
                        tuple(round(float(arpu_map[period]), 6) for period in overlap),
                    )
                    if signature in seen_arpu_signatures:
                        continue
                    seen_arpu_signatures.add(signature)
                    aligned_arpu_candidates.append((candidate, {period: float(arpu_map[period]) for period in overlap}, explained))
                if len(aligned_arpu_candidates) > 1:
                    note = (
                        "memberships x observed ARPU not used: multiple distinct ARPU series reconcile to the perimeter; "
                        "their geographic/segment scope cannot be disambiguated from the stored definitions"
                    )
                    if note not in diagnostics:
                        diagnostics.append(note)
                    continue
                if not aligned_arpu_candidates:
                    note = (
                        "memberships_x_derived_arpu rejected: no independently observed ARPU series both aligns with the "
                        "membership/revenue perimeter and reconciles economically; deriving ARPU as revenue / memberships "
                        "would algebraically reproduce historical revenue" + ("; reported regional ARPU series did not reconcile to global memberships" if arpu_series else "")
                    )
                    if note not in diagnostics:
                        diagnostics.append(note)
                    if reconstruction_candidate is None:
                        perimeter_growths = _growth_observations(perimeter_series)
                        if len(perimeter_growths) >= 1:
                            path = _damped_growth_path(perimeter_growths, horizon)
                            reconstruction_candidate = _build_candidate(
                                "memberships_x_derived_arpu_identity_reconstruction",
                                "historical identity reconstruction only: memberships x (revenue/memberships) reproduces reported revenue; NOT an independent operating forecast",
                                horizon,
                                revenue_growth=path,
                                observed_growth_rates=perimeter_growths,
                                explained_share=1.0,
                                residual_share=0.0,
                                independently_forecast_revenue_share=0.0,
                                observation_count=len(common_periods),
                                series_used=[member_series, revenue_series, perimeter_series],
                                factor_freshness=[member_freshness],
                                identity_formula="average_memberships[t] x (perimeter_revenue[t] / average_memberships[t]) = perimeter_revenue[t]",
                                economic_perimeter=perimeter_label,
                                independent_observations=[{"factor": "memberships", "metric": "memberships", "series": member_series.get("definition")}],
                                derived_observations=[{"factor": "arpu", "derived_from": "revenue / memberships (algebraically circular)"}],
                                historical_reconciliation={"explained_share_median": 1.0, "note": "identity is an algebraic reconstruction of reported revenue, not an independent signal"},
                                unresolved_differences=["ARPU is not independently observed; membership growth and revenue/membership growth offset when combined"],
                                limitations=[
                                    "derived ARPU is algebraically equal to perimeter revenue / memberships, so the identity carries no incremental independent forecasting information",
                                    "classified as historical_identity_reconstruction and excluded from independent operating forecast candidates",
                                ],
                                forecast_classification="historical_identity_reconstruction",
                                forecast_method_reliability="low",
                                scope_reliability="low",
                                historical_sample_quality=_sample_quality(len(common_periods), kind),
                                latest_joint_comparable_period=common_periods[-1],
                                effective_forecast_evidence_freshness=_effective_factor_freshness([member_freshness]),
                                evidence_ids=[*(member_series.get("evidence_ids") or []), *(revenue_series.get("evidence_ids") or [])],
                            )
                    continue
                observed_arpu, arpu_map_full, explained = aligned_arpu_candidates[0]
                arpu_map = {period: arpu_map_full[period] for period in common_periods if period in arpu_map_full}
                common_periods = [period for period in common_periods if period in arpu_map]
                if len(common_periods) < minimum:
                    continue
                arpu_factor_series = _derived_series(
                    observed_arpu,
                    arpu_map,
                    metric="arpu",
                    definition=f"reported {observed_arpu.get('definition')}",
                    unit="currency_per_unit",
                )
                arpu_factor_series["period_kind"] = kind
                arpu_freshness = _factor_record(
                    arpu_factor_series,
                    cutoff_date=cutoff_date,
                    history_data=history_data,
                    factor_role="independently_observed_factor",
                    essential=True,
                    latest_joint_period=common_periods[-1],
                )
                if not _factor_eligible_for_independent_forecast(arpu_freshness):
                    note = f"memberships identity not used: ARPU freshness {arpu_freshness['freshness_status']}"
                    if note not in diagnostics:
                        diagnostics.append(note)
                    continue
                member_factor_series = _derived_series(
                    member_series,
                    {period: stock_map[period] for period in common_periods},
                    metric="memberships",
                    definition=member_series.get("definition"),
                    unit="millions",
                )
                member_factor_series["period_kind"] = kind
                historical_reconciliation = []
                for period in common_periods:
                    expected = average_members[period] * arpu_map[period]
                    actual = float(perimeter_map[period])
                    historical_reconciliation.append(
                        {
                            "period_end": period,
                            "identity_revenue": expected,
                            "reported_perimeter_revenue": actual,
                            "residual": actual - expected,
                            "residual_share": (actual - expected) / actual if actual else None,
                        }
                    )
                explained = statistics.median(item["identity_revenue"] / item["reported_perimeter_revenue"] for item in historical_reconciliation if item["reported_perimeter_revenue"] > 0)
                residual_rows = [item for item in historical_reconciliation if item["residual"] < 0 and abs(item["residual_share"] or 0) > 0.01]
                if residual_rows:
                    note = "memberships x observed ARPU not used: identity revenue exceeds reported perimeter revenue in historical periods"
                    if note not in diagnostics:
                        diagnostics.append(note)
                    continue
                residual_share = max(0.0, 1.0 - explained)
                member_growth = _growth_observations(member_factor_series)
                arpu_growth = _growth_observations(arpu_factor_series)
                if len(member_growth) < 2 or len(arpu_growth) < 2:
                    continue
                member_growth_path = _damped_growth_path(member_growth, horizon)
                arpu_growth_path = _damped_growth_path(arpu_growth, horizon)
                base_members = average_members[common_periods[-1]]
                base_arpu = arpu_map[common_periods[-1]]
                base_perimeter = float(perimeter_map[common_periods[-1]])
                residual_series = _derived_series(
                    perimeter_series,
                    {period: max(0.0, float(perimeter_map[period]) - average_members[period] * arpu_map[period]) for period in common_periods},
                    metric="membership_residual_revenue",
                    definition="reported perimeter revenue minus identity revenue",
                )
                residual_growths = _growth_observations(residual_series)
                residual_path = _damped_growth_path(residual_growths, horizon) if residual_growths else [0.0] * horizon
                avg_members = base_members
                arpu_level = base_arpu
                residual_level = base_perimeter - base_members * base_arpu
                previous_total = base_perimeter
                total_growths = []
                for index in range(horizon):
                    avg_members *= 1.0 + member_growth_path[index]
                    arpu_level *= 1.0 + arpu_growth_path[index]
                    residual_level *= 1.0 + residual_path[index]
                    total_now = avg_members * arpu_level + residual_level
                    total_growths.append(round(total_now / previous_total - 1.0, 10) if previous_total else 0.0)
                    previous_total = total_now
                observed_combined = [round((1.0 + member_growth[index]) * (1.0 + arpu_growth[index]) - 1.0, 10) for index in range(min(len(member_growth), len(arpu_growth)))]
                latest_publication = (
                    max(str(obs.get("available_at") or obs.get("published_at") or "") for obs in member_factor_series.get("observations") or []) if member_factor_series.get("observations") else None
                )
                limitations = [
                    "average active memberships are estimated as the average of opening and closing membership stock (documented assumption; not a reported average)",
                    f"identity perimeter is {perimeter_label}; residual revenue is forecast separately and is not assigned to a fabricated driver",
                    "membership, ARPU and residual growth paths are estimated separately from their own observations; no combined historical revenue growth is damped",
                ]
                if not subscription_perimeter:
                    limitations.append("consolidated revenue is broader than subscription revenue; non-subscription/advertising revenue remains in the explicit residual")
                return _build_candidate(
                    "memberships_x_observed_arpu",
                    "forecast average memberships x independently observed ARPU + explicit residual revenue",
                    horizon,
                    revenue_growth=total_growths,
                    observed_growth_rates=observed_combined,
                    explained_share=explained,
                    residual_share=residual_share,
                    independently_forecast_revenue_share=explained,
                    observation_count=len(common_periods),
                    series_used=[member_series, revenue_series, perimeter_series, observed_arpu],
                    factor_freshness=[member_freshness, arpu_freshness],
                    identity_formula="average memberships[t] x ARPU[t] + residual[t]",
                    economic_perimeter=perimeter_label,
                    independent_observations=[
                        {"factor": "memberships", "metric": "memberships", "series": member_series.get("definition")},
                        {"factor": "arpu", "metric": "arpu", "series": observed_arpu.get("definition")},
                    ],
                    derived_observations=[
                        {"factor": "average_memberships", "derived_from": "opening/closing membership stock (documented average assumption)"},
                        {"factor": "residual_revenue", "derived_from": "reported perimeter revenue - identity revenue"},
                    ],
                    historical_reconciliation={"rows": historical_reconciliation, "explained_share_median": explained, "residual_share": residual_share},
                    unresolved_differences=[],
                    limitations=limitations,
                    forecast_classification="independently_forecast_factor",
                    forecast_method_reliability="medium",
                    scope_reliability="high" if residual_share <= 0.02 and subscription_perimeter else "medium" if residual_share <= 0.1 else "low",
                    historical_sample_quality=_sample_quality(len(common_periods), kind),
                    latest_joint_comparable_period=common_periods[-1],
                    effective_forecast_evidence_freshness=_effective_factor_freshness([member_freshness, arpu_freshness]),
                    evidence_ids=[*(member_series.get("evidence_ids") or []), *(revenue_series.get("evidence_ids") or []), *(observed_arpu.get("evidence_ids") or [])],
                    extra={"latest_publication_date": latest_publication, "factor_growth_paths": {"memberships": member_growth_path, "arpu": arpu_growth_path, "residual": residual_path}},
                )
    return reconstruction_candidate


def _candidate_units_price(  # pylint: disable=too-many-locals
    history_data: dict, _base_revenue: float, horizon: int, cutoff_date: date, diagnostics: list[str]
) -> dict | None:
    for kind, minimum in (("quarter", 6), ("annual", 3)):
        units_series = _series_for(history_data, "units_sold", period_kind=kind, unit="units", definition_contains="new")
        if not units_series:
            units_series = _series_for(
                history_data,
                "units_sold",
                period_kind=kind,
                unit="units",
                where=lambda row: not any(token in str(row.get("definition") or "").lower() for token in ("used", "active", "installed")),
            )
        revenues = _series_for(history_data, "revenue", period_kind=kind, unit="m", exclude_definition="adjusted")
        service_revenues = _series_for(history_data, "service_revenue", period_kind=kind, unit="m", exclude_definition="adjusted")
        if not units_series:
            continue
        if not service_revenues:
            diagnostics.append(
                "units x realized price identity not used: installed-base/service revenue perimeter unavailable; "
                "consolidated revenue / equipment units would conflate service/upgrade/other revenue and is not treated as realized equipment price"
            )
            continue
        for units in units_series:
            for revenue in revenues:
                service = service_revenues[0]
                aligned_units = _align_level_series(units, revenue)
                service_map = {str(obs.get("period_end")): obs.get("value") for obs in service.get("observations") or []}
                common = [period for period, _unit, _rev in aligned_units if isinstance(service_map.get(period), (int, float)) and _rev > float(service_map[period]) > 0]
                if len(common) < minimum:
                    continue
                unit_map = {period: float(unit) for period, unit, _rev in aligned_units if period in common and unit > 0}
                rev_map = {period: float(rev) for period, _unit, rev in aligned_units if period in common}
                common = [period for period in common if period in unit_map]
                if len(common) < minimum:
                    continue
                service_map = {period: float(service_map[period]) for period in common}
                non_service_map = {period: rev_map[period] - service_map[period] for period in common}
                price_map = {period: non_service_map[period] / unit_map[period] for period in common}
                joint = common[-1]
                unit_fresh = _factor_record(units, cutoff_date=cutoff_date, history_data=history_data, factor_role="independently_observed_factor", essential=True, latest_joint_period=joint)
                service_fresh = _factor_record(service, cutoff_date=cutoff_date, history_data=history_data, factor_role="independently_observed_factor", essential=True, latest_joint_period=joint)
                if not (_factor_eligible_for_independent_forecast(unit_fresh) and _factor_eligible_for_independent_forecast(service_fresh)):
                    note = f"units x price identity not used: essential factor freshness unit={unit_fresh['freshness_status']} service={service_fresh['freshness_status']}"
                    if note not in diagnostics:
                        diagnostics.append(note)
                    continue
                service_definition = str(service.get("definition") or "")
                service_lower = service_definition.lower()
                subset_tokens = ("of which", "portion", "component", "subset", "installed base management")
                service_perimeter_exhaustive = not any(token in service_lower for token in subset_tokens)
                non_service_label = (
                    "reported equipment revenue (total revenue - total reported service revenue)"
                    if service_perimeter_exhaustive
                    else "derived non-service revenue proxy (total revenue less the reported service subset; includes system sales and other service/field-option revenue not separately observed)"
                )
                price_series = _derived_series(
                    revenue,
                    price_map,
                    metric="realized_equipment_price" if service_perimeter_exhaustive else "derived_non_service_price",
                    definition=f"derived aggregate price = {non_service_label} / reported new-system units",
                    unit="currency_per_unit",
                )
                price_series["period_kind"] = kind
                price_fresh = _factor_record(
                    price_series,
                    cutoff_date=cutoff_date,
                    history_data=history_data,
                    factor_role="derived_operating_factor",
                    essential=True,
                    derived_from=f"{non_service_label} / units",
                    latest_joint_period=joint,
                )
                unit_factor_series = _derived_series(units, unit_map, metric="units_sold", definition=units.get("definition"), unit="units")
                unit_factor_series["period_kind"] = kind
                service_factor_series = _derived_series(service, service_map, metric="service_revenue", definition=service.get("definition"), unit="m")
                service_factor_series["period_kind"] = kind
                total_factor_series = _derived_series(revenue, rev_map, metric="revenue", definition=revenue.get("definition"), unit="m")
                total_factor_series["period_kind"] = kind
                unit_growths = _growth_observations(unit_factor_series)
                service_growths = _growth_observations(service_factor_series)
                price_growths = _growth_observations(price_series)
                observed_total_growths = _growth_observations(total_factor_series)
                if len(unit_growths) < 2 or len(price_growths) < 2 or len(service_growths) < 1:
                    continue
                unit_path = _damped_growth_path(unit_growths, horizon)
                price_path = _damped_growth_path(price_growths, horizon)
                service_path = _damped_growth_path(service_growths, horizon)
                base_units = unit_map[joint]
                base_price = price_map[joint]
                base_service = service_map[joint]
                base_non_service = non_service_map[joint]
                base_total = rev_map[joint]
                non_service_share = base_non_service / base_total if base_total else 0.0
                service_share = base_service / base_total if base_total else 0.0
                unit_level, price_level, service_level = base_units, base_price, base_service
                previous_total = base_total
                total_growths = []
                for index in range(horizon):
                    unit_level *= 1.0 + unit_path[index]
                    price_level *= 1.0 + price_path[index]
                    service_level *= 1.0 + service_path[index]
                    total_now = unit_level * price_level + service_level
                    total_growths.append(round(total_now / previous_total - 1.0, 10) if previous_total else 0.0)
                    previous_total = total_now
                unresolved: list[str] = []
                if not service_perimeter_exhaustive:
                    unresolved.append(
                        "reported service series is a subset ('of which installed-base management sales'); "
                        "the non-service residual also contains other service/field-option revenue and is not pure equipment revenue"
                    )
                    unresolved.append("reported new-system units do not distinguish new versus used systems within the non-service proxy; derived price is conditional on that mix")
                limitations = [
                    "realized equipment/non-service price is a derived aggregate proxy from revenue / units, not an independently disclosed selling price; product mix is not observed",
                    "service/installed-base revenue is independently observed and forecast separately; units are independently observed; the aggregate non-service price is a derived operating factor",
                    "consolidated revenue is split explicitly into service revenue plus non-service residual; no fabricated other-revenue bucket is added",
                    "factor paths are estimated separately from their own observations; no combined historical revenue growth is damped",
                ]
                if not service_perimeter_exhaustive:
                    limitations.append("service definition is a reported subset, not total service revenue; equipment/non-service boundary is a proxy and scope reliability is low")
                if kind == "quarter":
                    limitations.append("quarterly observations available; mix shifts can affect the aggregate derived price")
                return _build_candidate(
                    "equipment_units_x_derived_price_plus_service",
                    "units x derived non-service price + independently forecast service revenue (conditional on service perimeter completeness)",
                    horizon,
                    revenue_growth=total_growths,
                    observed_growth_rates=observed_total_growths,
                    explained_share=1.0,
                    residual_share=0.0,
                    independently_forecast_revenue_share=service_share,
                    observation_count=len(common),
                    series_used=[units, revenue, service, price_series],
                    factor_freshness=[unit_fresh, service_fresh, price_fresh],
                    identity_formula="units[t] x derived_non_service_price[t] + service_revenue[t] = reported_total_revenue[t]",
                    economic_perimeter=f"{non_service_label} plus reported service revenue ({service_definition})",
                    independent_observations=[
                        {"factor": "units_sold", "metric": "units_sold", "series": units.get("definition")},
                        {"factor": "service_revenue", "metric": "service_revenue", "series": service_definition, "perimeter_exhaustive": service_perimeter_exhaustive},
                    ],
                    derived_observations=[
                        {"factor": "non_service_revenue", "derived_from": "total revenue - reported service revenue", "perimeter_exhaustive": service_perimeter_exhaustive},
                        {"factor": "derived_non_service_price", "derived_from": "non-service revenue / units"},
                    ],
                    historical_reconciliation={
                        "explained_share_median": 1.0,
                        "non_service_revenue_share": round(non_service_share, 4),
                        "service_revenue_share": round(service_share, 4),
                        "residual_share": 0.0,
                        "residual_revenue": base_total - base_non_service - base_service,
                        "service_perimeter_exhaustive": service_perimeter_exhaustive,
                        "reported_service_definition": service_definition,
                    },
                    unresolved_differences=unresolved,
                    limitations=limitations,
                    forecast_classification="conditional_operating_forecast",
                    forecast_method_reliability="low" if not service_perimeter_exhaustive else "medium",
                    scope_reliability="low" if not service_perimeter_exhaustive else "medium" if service_share > 0 else "low",
                    historical_sample_quality=_sample_quality(len(common), kind),
                    latest_joint_comparable_period=joint,
                    effective_forecast_evidence_freshness=_effective_factor_freshness([unit_fresh, service_fresh, price_fresh]),
                    evidence_ids=[*(units.get("evidence_ids") or []), *(revenue.get("evidence_ids") or []), *(service.get("evidence_ids") or [])],
                    extra={
                        "factor_growth_paths": {"units": unit_path, "derived_price": price_path, "service_revenue": service_path},
                        "derived_price_used": True,
                        "service_revenue_share": round(service_share, 4),
                        "non_service_revenue_share": round(non_service_share, 4),
                        "independently_forecast_revenue_share": round(service_share, 4),
                    },
                )
    return None


def _candidate_airline(  # pylint: disable=too-many-locals,too-many-return-statements,too-many-branches,too-many-statements
    history_data: dict, _base_revenue: float, horizon: int, cutoff_date: date, diagnostics: list[str]
) -> dict | None:
    asm_series = _series_for(history_data, "available_seat_miles", period_kind="annual", unit="millions")
    load_series = _series_for(history_data, "load_factor", period_kind="annual", unit="fraction", definition_contains="passenger")
    yield_series = _series_for(
        history_data,
        "passenger_yield",
        period_kind="annual",
        unit="currency_per_unit",
        definition_contains="passenger",
        exclude_definition="dividend",
    )
    revenue_series = _series_for(history_data, "revenue", period_kind="annual", unit="m", exclude_definition="adjusted")
    rpm_series = _series_for(history_data, "revenue_passenger_miles", period_kind="annual", unit="millions")
    if not (asm_series and load_series and yield_series and revenue_series):
        return None
    asm, load, yld, revenue = asm_series[0], load_series[0], yield_series[0], revenue_series[0]
    maps = [{str(obs.get("period_end")): obs.get("value") for obs in series.get("observations") or []} for series in (asm, load, yld, revenue)]
    common = sorted(set(maps[0]) & set(maps[1]) & set(maps[2]) & set(maps[3]))
    if len(common) < 2:
        return None
    # Infer the yield convention by requiring implied passenger revenue to be positive and
    # economically contained in reported total revenue. No residual is overwritten or fabricated.
    scale_candidates = [0.01, 1.0, 0.001]
    best_scale = None
    best_explained = -1.0
    for scale in scale_candidates:
        implied_shares = []
        valid = True
        for period in common:
            asm_v, load_v, yield_v, rev_v = (maps[index][period] for index in range(4))
            if not all(isinstance(v, (int, float)) for v in (asm_v, load_v, yield_v, rev_v)) or rev_v <= 0:
                valid = False
                break
            passenger = float(asm_v) * float(load_v) * float(yield_v) * scale
            implied_shares.append(passenger / float(rev_v))
        if not valid or not implied_shares:
            continue
        median_share = statistics.median(implied_shares)
        if 0.4 <= median_share <= 1.0 and all(0.0 <= share <= 1.02 for share in implied_shares) and median_share > best_explained:
            best_scale = scale
            best_explained = median_share
    if best_scale is None:
        note = "airline capacity x load x yield identity not used: implied passenger revenue could not be reconciled to reported total revenue under a plausible yield convention"
        if note not in diagnostics:
            diagnostics.append(note)
        return None
    rows = []
    for period in common:
        asm_v, load_v, yield_v, rev_v = (maps[index][period] for index in range(4))
        if not all(isinstance(v, (int, float)) for v in (asm_v, load_v, yield_v, rev_v)) or rev_v <= 0:
            continue
        rpm = float(asm_v) * float(load_v)
        passenger = rpm * float(yield_v) * best_scale
        rows.append(
            {
                "period_end": period,
                "asm": float(asm_v),
                "load_factor": float(load_v),
                "yield": float(yield_v),
                "rpm": rpm,
                "passenger_revenue": passenger,
                "revenue": float(rev_v),
                "residual": float(rev_v) - passenger,
            }
        )
    if len(rows) < 2:
        return None
    explained = statistics.median(row["passenger_revenue"] / row["revenue"] for row in rows if row["revenue"] > 0)
    if not 0.4 <= explained <= 1.0 or any(row["residual"] < 0 for row in rows):
        return None
    residual_share = max(0.0, 1.0 - explained)
    latest = common[-1]
    asm_fresh = _factor_record(asm, cutoff_date=cutoff_date, history_data=history_data, factor_role="independently_observed_factor", essential=True, latest_joint_period=latest)
    load_fresh = _factor_record(load, cutoff_date=cutoff_date, history_data=history_data, factor_role="independently_observed_factor", essential=True, latest_joint_period=latest)
    yld_fresh = _factor_record(yld, cutoff_date=cutoff_date, history_data=history_data, factor_role="independently_observed_factor", essential=True, latest_joint_period=latest)
    if not all(_factor_eligible_for_independent_forecast(item) for item in (asm_fresh, load_fresh, yld_fresh)):
        note = "airline identity not used: essential factor freshness insufficient"
        if note not in diagnostics:
            diagnostics.append(note)
        return None
    asm_series_aligned = {**asm, "observations": [{"period_end": row["period_end"], "value": row["asm"]} for row in rows]}
    load_series_aligned = {**load, "observations": [{"period_end": row["period_end"], "value": row["load_factor"]} for row in rows]}
    yld_series_aligned = {**yld, "observations": [{"period_end": row["period_end"], "value": row["yield"]} for row in rows]}
    residual_series_aligned = _derived_series(
        revenue,
        {row["period_end"]: row["residual"] for row in rows},
        metric="airline_residual_revenue",
        definition="reported total revenue - derived passenger revenue (cargo/ancillary/other and any yield-convention residual)",
    )
    asm_growths = _growth_observations(asm_series_aligned)
    yld_growths = _growth_observations(yld_series_aligned)
    residual_growths = _growth_observations(residual_series_aligned)
    if len(asm_growths) < 1 or len(yld_growths) < 1:
        return None
    asm_path = _damped_growth_path(asm_growths, horizon)
    yield_path = _damped_growth_path(yld_growths, horizon)
    load_forecast_levels, load_growths, _ = _factor_forecast_path(load_series_aligned, "annual", horizon, factor="load_factor")
    residual_path = _damped_growth_path(residual_growths, horizon) if residual_growths else [0.0] * horizon
    base_asm, base_load, base_yield = rows[-1]["asm"], rows[-1]["load_factor"], rows[-1]["yield"]
    base_residual = rows[-1]["residual"]
    asm_level, yield_level, residual_level = base_asm, base_yield, base_residual
    previous_total = rows[-1]["revenue"]
    total_growths = []
    for index in range(horizon):
        asm_level *= 1.0 + asm_path[index]
        yield_level *= 1.0 + yield_path[index]
        load_level = load_forecast_levels[index] if index < len(load_forecast_levels) else base_load
        load_level = min(1.0, max(0.0, load_level))
        residual_level *= 1.0 + residual_path[index]
        passenger = asm_level * load_level * yield_level * best_scale
        total_now = passenger + residual_level
        total_growths.append(round(total_now / previous_total - 1.0, 10) if previous_total else 0.0)
        previous_total = total_now
    observed_combined = []
    for index, row in enumerate(rows):
        if index == 0:
            continue
        prior = rows[index - 1]
        if prior["asm"] and prior["load_factor"] and prior["yield"]:
            passenger_growth = (row["passenger_revenue"] / prior["passenger_revenue"] - 1.0) if prior["passenger_revenue"] else 0.0
            observed_combined.append(passenger_growth)
    rpm_reconciliation = []
    if rpm_series:
        rpm_map = {str(obs.get("period_end")): obs.get("value") for obs in rpm_series[0].get("observations") or []}
        for row in rows:
            reported_rpm = rpm_map.get(row["period_end"])
            if isinstance(reported_rpm, (int, float)) and reported_rpm > 0:
                rpm_reconciliation.append(
                    {
                        "period_end": row["period_end"],
                        "implied_rpm": row["rpm"],
                        "reported_rpm": float(reported_rpm),
                        "relative_difference": row["rpm"] / float(reported_rpm) - 1.0,
                    }
                )
    limitations = [
        (
            f"passenger yield scale factor {best_scale:g} inferred by reconciling implied passenger revenue to reported total revenue; "
            "residual includes cargo, ancillary/other revenue and any remaining convention difference"
        ),
        "capacity (ASM), load factor and yield are forecast separately with their own trajectories; forecast load factor is bounded to [0,1]",
        "the non-passenger residual is explicitly preserved and forecast separately rather than redistributed or overwritten",
        "only annual comparable periods were available; small samples yield a conditional low-confidence forecast",
    ]
    return _build_candidate(
        "capacity_load_yield",
        "forecast available seat miles x forecast load factor x forecast passenger yield + explicit non-passenger residual",
        horizon,
        revenue_growth=total_growths,
        observed_growth_rates=observed_combined,
        explained_share=explained,
        residual_share=residual_share,
        independently_forecast_revenue_share=explained,
        observation_count=len(rows),
        series_used=[asm, load, yld, revenue],
        factor_freshness=[asm_fresh, load_fresh, yld_fresh],
        identity_formula="ASM[t] x load_factor[t] x passenger_yield[t] x yield_scale + non_passenger_residual[t]",
        economic_perimeter="passenger revenue (available seat miles x load factor x yield) plus explicit non-passenger/other residual to reported total revenue",
        independent_observations=[
            {"factor": "available_seat_miles", "metric": "available_seat_miles"},
            {"factor": "load_factor", "metric": "load_factor"},
            {"factor": "passenger_yield", "metric": "passenger_yield"},
        ],
        derived_observations=[{"factor": "non_passenger_residual_revenue", "derived_from": "reported total revenue - implied passenger revenue"}],
        historical_reconciliation={
            "explained_share_median": explained,
            "passenger_revenue_share": explained,
            "residual_share": residual_share,
            "yield_scale_factor": best_scale,
            "rows": [{"period_end": row["period_end"], "passenger_revenue": row["passenger_revenue"], "residual": row["residual"], "reported_revenue": row["revenue"]} for row in rows],
            "rpm_reconciliation": rpm_reconciliation,
        },
        unresolved_differences=[],
        limitations=limitations,
        forecast_classification="conditional_operating_forecast",
        forecast_method_reliability="low",
        scope_reliability="medium",
        historical_sample_quality=_sample_quality(len(rows), "annual"),
        latest_joint_comparable_period=latest,
        effective_forecast_evidence_freshness=_effective_factor_freshness([asm_fresh, load_fresh, yld_fresh]),
        evidence_ids=[*(asm.get("evidence_ids") or []), *(load.get("evidence_ids") or []), *(yld.get("evidence_ids") or []), *(revenue.get("evidence_ids") or [])],
        extra={
            "factor_growth_paths": {"available_seat_miles": asm_path, "load_factor": load_growths, "passenger_yield": yield_path, "residual": residual_path},
            "yield_scale_factor": best_scale,
        },
    )


def _candidate_components(  # pylint: disable=too-many-branches
    history_data: dict, _base_revenue: float, horizon: int, cutoff_date: date, diagnostics: list[str]
) -> dict | None:
    component_metrics = ("subscription_revenue", "product_revenue", "services_revenue")
    for kind, minimum in (("quarter", 8), ("annual", 2)):
        revenues = _series_for(history_data, "revenue", period_kind=kind, unit="m", exclude_definition="adjusted")
        if not revenues:
            continue
        revenue = revenues[0]
        components = []
        for metric in component_metrics:
            candidates = _series_for(history_data, metric, period_kind=kind, unit="m", exclude_definition="total")
            if candidates:
                components.append((metric, candidates[0]))
        if len(components) < 2:
            continue
        maps = {metric: {str(obs.get("period_end")): obs.get("value") for obs in series.get("observations") or []} for metric, series in components}
        rev_map = {str(obs.get("period_end")): obs.get("value") for obs in revenue.get("observations") or []}
        common = sorted(period for period in rev_map if all(period in maps[metric] for metric, _series in components))
        if len(common) < minimum:
            continue
        joint = common[-1]
        component_freshness = [
            _factor_record(series, cutoff_date=cutoff_date, history_data=history_data, factor_role="independently_observed_factor", essential=True, latest_joint_period=joint)
            for _metric, series in components
        ]
        if any(not _factor_eligible_for_independent_forecast(item) for item in component_freshness):
            statuses = ",".join(f"{item['factor']}={item['freshness_status']}" for item in component_freshness)
            note = f"component revenue trend not used: essential component freshness not usable ({statuses})"
            if note not in diagnostics:
                diagnostics.append(note)
            continue
        explained_values, residual_values = [], []
        component_obs: dict[str, list[dict]] = {}
        for period in common:
            total = sum(float(maps[metric][period]) for metric, _series in components)
            rev = float(rev_map[period])
            if rev > 0:
                explained_values.append(total / rev)
                residual_values.append({"period_end": period, "value": rev - total})
            for metric, _series in components:
                component_obs.setdefault(metric, []).append({"period_end": period, "value": maps[metric][period]})
        if not explained_values:
            continue
        explained = statistics.median(explained_values)
        if explained < 0.6:
            continue
        if explained > 1.02 or any(item["value"] < -abs(float(rev_map[item["period_end"]])) * 0.01 for item in residual_values):
            note = "component revenue trend not used: reported components sum to more than consolidated revenue; definitions appear overlapping rather than mutually exclusive"
            if note not in diagnostics:
                diagnostics.append(note)
            continue
        residual_share = max(0.0, 1.0 - explained)
        base_component_levels = {metric: float(maps[metric][common[-1]]) for metric, _series in components}
        base_total = float(rev_map[common[-1]])
        component_paths = {}
        missing_component_growth = False
        for metric, series in components:
            growths = _growth_observations({**series, "period_kind": kind, "observations": component_obs.get(metric) or []})
            if len(growths) < 1:
                missing_component_growth = True
                break
            component_paths[metric] = _damped_growth_path(growths, horizon)
        if missing_component_growth:
            continue
        residual_series = {"period_kind": kind, "observations": residual_values}
        residual_growths = _growth_observations(residual_series)
        residual_path = _damped_growth_path(residual_growths, horizon) if residual_growths else [0.0] * horizon
        forecast_levels = {metric: base_component_levels[metric] for metric in base_component_levels}
        residual_level = max(0.0, float(residual_values[-1]["value"]))
        observed_growths = []
        previous_total = base_total
        for index in range(horizon):
            for metric in forecast_levels:
                forecast_levels[metric] *= 1.0 + component_paths[metric][index]
            residual_level *= 1.0 + residual_path[index]
            new_total = sum(forecast_levels.values()) + residual_level
            observed_growths.append(round(new_total / previous_total - 1.0, 10) if previous_total else 0.0)
            previous_total = new_total
        total_revenue_series = {
            **revenue,
            "period_kind": kind,
            "observations": [{"period_end": period, "value": rev_map[period]} for period in common],
        }
        combined_observed = _growth_observations(total_revenue_series) or [0.0]
        limitations = [
            (
                "component revenues are independently observed, mutually exclusive reported product lines forecast separately with their own damped trends; "
                "residual revenue is explicit and not assigned to a fabricated driver"
            ),
            "quarterly component revenue seasonality addressed only by same-quarter year-over-year growth",
        ]
        unresolved = []
        if residual_share <= 0.0001:
            limitations.append("reported components sum to consolidated revenue; residual is zero, not a fabricated balancing item")
        return _build_candidate(
            "component_revenue_trend",
            "sum of independently forecast reported product-line component revenues + explicit residual",
            horizon,
            revenue_growth=observed_growths,
            observed_growth_rates=combined_observed,
            explained_share=explained,
            residual_share=residual_share,
            independently_forecast_revenue_share=min(1.0, explained),
            observation_count=len(common),
            series_used=[revenue, *[series for _metric, series in components]],
            factor_freshness=component_freshness,
            identity_formula="sum(reported product-line component revenue[t]) + residual[t]",
            economic_perimeter="reported product-line revenue components (subscription + product + services) reconciled to consolidated revenue",
            independent_observations=[{"factor": metric, "metric": metric, "series": series.get("definition")} for metric, series in components],
            derived_observations=[{"factor": "residual_revenue", "derived_from": "consolidated revenue - sum reported components"}] if residual_share > 0.0001 else [],
            historical_reconciliation={
                "explained_share_median": explained,
                "residual_share": residual_share,
                "residual_revenue": float(residual_values[-1]["value"]),
                "rows": [
                    {
                        "period_end": period,
                        "reported_total": rev_map[period],
                        "component_sum": sum(float(maps[metric][period]) for metric, _series in components),
                        "residual": rev_map[period] - sum(float(maps[metric][period]) for metric, _series in components),
                    }
                    for period in common
                ],
            },
            unresolved_differences=unresolved,
            limitations=limitations,
            forecast_classification="independently_forecast_factor",
            forecast_method_reliability="high" if len(combined_observed) >= 4 else "medium",
            scope_reliability="high" if residual_share <= 0.02 else "medium",
            historical_sample_quality=_sample_quality(len(common), kind),
            latest_joint_comparable_period=common[-1],
            effective_forecast_evidence_freshness=_effective_factor_freshness(component_freshness),
            evidence_ids=[*(revenue.get("evidence_ids") or []), *[eid for _metric, series in components for eid in (series.get("evidence_ids") or [])]],
            extra={"component_paths": {metric: [round(v, 6) for v in path] for metric, path in component_paths.items()}, "residual_growth_path": [round(v, 6) for v in residual_path]},
        )
    return None


def _candidate_kpi_component(history_data: dict, _base_revenue: float, horizon: int, cutoff_date: date, diagnostics: list[str]) -> dict | None:
    for kind, minimum in (("annual", 2), ("quarter", 4)):
        kpi_series = _series_for(history_data, "same_store_revenue", period_kind=kind, unit="m")
        revenues = _series_for(history_data, "revenue", period_kind=kind, unit="m", exclude_definition="adjusted")
        for kpi in kpi_series:
            for revenue in revenues:
                aligned = _align_level_series(kpi, revenue)
                if len(aligned) < minimum:
                    continue
                joint = aligned[-1][0]
                if any(not (total > kpi_value > 0) for _period, kpi_value, total in aligned):
                    note = "same-store component identity not used: KPI value is not strictly below reported total revenue in every comparable period"
                    if note not in diagnostics:
                        diagnostics.append(note)
                    continue
                kpi_freshness = _factor_record(kpi, cutoff_date=cutoff_date, history_data=history_data, factor_role="independently_observed_factor", essential=True, latest_joint_period=joint)
                if not _factor_eligible_for_independent_forecast(kpi_freshness):
                    continue
                kpi_aligned_series = _derived_series(kpi, {period: kpi_value for period, kpi_value, _total in aligned}, metric="same_store_revenue", definition=kpi.get("definition"), unit="m")
                kpi_aligned_series["period_kind"] = kind
                growths = _growth_observations(kpi_aligned_series)
                if len(growths) < 1:
                    continue
                residual = [{"period_end": period, "value": total - kpi_value} for period, kpi_value, total in aligned]
                explained = statistics.median(kpi_value / total for _period, kpi_value, total in aligned if total > 0)
                residual_share = max(0.0, min(1.0, 1.0 - explained))
                residual_growths = _growth_observations({"period_kind": kind, "observations": residual})
                residual_path = _damped_growth_path(residual_growths, horizon) if residual_growths else [0.0] * horizon
                kpi_path = _damped_growth_path(growths, horizon)
                base_kpi = float(aligned[-1][1])
                base_residual = float(aligned[-1][2]) - base_kpi
                kpi_level, residual_level = base_kpi, base_residual
                previous_total = float(aligned[-1][2])
                observed = []
                for index in range(horizon):
                    kpi_level *= 1.0 + kpi_path[index]
                    residual_level *= 1.0 + residual_path[index]
                    new_total = kpi_level + residual_level
                    observed.append(round(new_total / previous_total - 1.0, 10) if previous_total else 0.0)
                    previous_total = new_total
                limitations = [
                    "same-store revenue is an independently observed recurring operating component; acquisition/development residual is explicit and forecast separately, not redistributed",
                    "few comparable periods available; low-confidence trend" if len(aligned) < 4 else "",
                ]
                limitations = [item for item in limitations if item]
                return _build_candidate(
                    "component_kpi_trend",
                    "independently forecast same-store revenue component + explicit non-same-store residual",
                    horizon,
                    revenue_growth=observed,
                    observed_growth_rates=growths,
                    explained_share=explained,
                    residual_share=residual_share,
                    independently_forecast_revenue_share=explained,
                    observation_count=len(aligned),
                    series_used=[kpi, revenue],
                    factor_freshness=[kpi_freshness],
                    identity_formula="same_store_revenue[t] + non_same_store_residual[t]",
                    economic_perimeter="same-store/rental revenue component reconciled to consolidated revenue",
                    independent_observations=[{"factor": "same_store_revenue", "metric": "same_store_revenue", "series": kpi.get("definition")}],
                    derived_observations=[{"factor": "non_same_store_residual", "derived_from": "consolidated revenue - same-store revenue"}],
                    historical_reconciliation={"explained_share_median": explained, "residual_share": residual_share},
                    unresolved_differences=[],
                    limitations=limitations,
                    forecast_classification="conditional_operating_forecast",
                    forecast_method_reliability="medium",
                    scope_reliability="medium",
                    historical_sample_quality=_sample_quality(len(aligned), kind),
                    latest_joint_comparable_period=joint,
                    effective_forecast_evidence_freshness=_effective_factor_freshness([kpi_freshness]),
                    evidence_ids=[*(kpi.get("evidence_ids") or []), *(revenue.get("evidence_ids") or [])],
                    extra={"factor_growth_paths": {"same_store_revenue": kpi_path, "residual": residual_path}},
                )
    return None


def _candidate_historical_revenue_trend(
    history_data: dict,
    horizon: int,
    cutoff_date: date,
    rejected_notes: list[str],
) -> dict | None:
    for kind, _minimum in (("quarter", 6), ("annual", 2)):
        revenues = _series_for(history_data, "revenue", period_kind=kind, unit="m", exclude_definition="adjusted")
        # A consolidated trend must not silently use a segment/geography revenue series
        # when a company-total series exists; segment series remain last-resort candidates
        # only when no consolidated series is comparable (labelled by their definition).
        revenues.sort(
            key=lambda row: (
                row.get("segment") is not None,
                not any(token in str(row.get("definition") or "").lower() for token in ("total", "consolidated")),
                str(row.get("definition") or "").lower(),
            )
        )
        for revenue in revenues:
            growths = _growth_observations(revenue)
            if len(growths) < 1:
                continue
            path = _damped_growth_path(growths, horizon)
            points = _series_points(revenue, cutoff_date)
            latest_joint = points[-1][0].isoformat() if points else None
            freshness = _factor_record(revenue, cutoff_date=cutoff_date, history_data=history_data, factor_role="historical_revenue_trend", essential=False, latest_joint_period=latest_joint)
            if freshness["freshness_status"] in {"stale", "discontinued", "definition_changed", "unavailable"}:
                note = f"historical revenue trend not used: latest reported revenue freshness is {freshness['freshness_status']} (replacement {freshness.get('replacement_indicator')})"
                if note not in rejected_notes:
                    rejected_notes.append(note)
                continue
            limitations = [
                "no defensible independent operating identity/factor series was available; result is a historical revenue trend, not an independent operating-driver forecast",
                *rejected_notes[:6],
            ]
            return _build_candidate(
                "historical_revenue_trend",
                "reported consolidated revenue historical trend (guidance-blind; NOT an independent operating-driver forecast)",
                horizon,
                revenue_growth=path,
                observed_growth_rates=growths,
                explained_share=0.0,
                residual_share=1.0,
                independently_forecast_revenue_share=0.0,
                observation_count=len(points),
                series_used=[revenue],
                factor_freshness=[freshness],
                identity_formula="reported revenue[t-1] x (1 + damped historical revenue trend[t])",
                economic_perimeter="consolidated reported revenue (no operating identity)",
                independent_observations=[],
                derived_observations=[],
                historical_reconciliation={"explained_share_median": 0.0, "note": "no operating identity established"},
                unresolved_differences=list(rejected_notes),
                limitations=limitations,
                forecast_classification="historical_revenue_trend",
                forecast_method_reliability="low",
                scope_reliability="low",
                historical_sample_quality=_sample_quality(len(points), kind),
                latest_joint_comparable_period=latest_joint,
                effective_forecast_evidence_freshness=_effective_factor_freshness([freshness]),
                evidence_ids=list(revenue.get("evidence_ids") or []),
            )
    return None


def _margin_history(history_data: dict, cutoff_date: date) -> tuple[list[float], list[str], dict | None, list[str], dict | None]:
    """Reported operating-margin history and source freshness; non-GAAP/adjusted never merged."""
    limitations: list[str] = []

    def _consolidated_first(row: dict) -> tuple:
        definition = str(row.get("definition") or "").lower()
        return (
            row.get("segment") is not None,
            not any(token in definition for token in ("total", "consolidated")),
            -int(row.get("observation_count") or 0),
        )

    for kind, minimum in (("annual", 2), ("quarter", 4)):
        incomes = _series_for(history_data, "operating_income", period_kind=kind, unit="m", accounting_basis="reported", exclude_definition="non-operating")
        revenues = _series_for(history_data, "revenue", period_kind=kind, unit="m", accounting_basis="reported", exclude_definition="adjusted")
        # Consolidated income must pair with consolidated revenue: a segment-level
        # "total" revenue series paired with consolidated income yields impossible
        # margins (>100%) and must not win selection merely for its definition label.
        incomes.sort(key=_consolidated_first)
        revenues.sort(key=_consolidated_first)
        for income in incomes:
            for revenue in revenues:
                aligned = _align_level_series(income, revenue)
                if len(aligned) < minimum:
                    continue
                values = [inc / rev for _period, inc, rev in aligned if rev > 0 and -1.5 < inc / rev < 1.5]
                if len(values) >= minimum and 0.02 < statistics.median(values) <= 1.0:
                    if kind == "quarter":
                        limitations.append("operating margin derived from quarterly reported operating income/revenue; last four-quarter average used as anchor")
                    income_fresh = _series_freshness(
                        income,
                        cutoff_date,
                        definition_changed=_definition_changed_for(history_data, "operating_income", income),
                    )
                    revenue_fresh = _series_freshness(
                        revenue,
                        cutoff_date,
                        definition_changed=_definition_changed_for(history_data, "revenue", revenue),
                    )
                    return (
                        values,
                        [period for period, _inc, _rev in aligned],
                        {"definition": f"{income.get('definition')} / {revenue.get('definition')}", "period_kind": kind, "basis": "reported"},
                        limitations,
                        {"income": income_fresh, "revenue": revenue_fresh, "reported_statement_margin": True},
                    )
    for kind, minimum in (("annual", 2), ("quarter", 4)):
        series = _series_for(
            history_data,
            "operating_margin",
            period_kind=kind,
            unit="fraction",
            accounting_basis="reported",
            exclude_definition="adjusted",
            where=lambda row: "operating" in str(row.get("definition") or "").lower(),
        )
        for row in series:
            values, periods = [], []
            for obs in row.get("observations") or []:
                end = _parse_date(obs.get("period_end"))
                value = obs.get("value")
                if end and end <= cutoff_date and isinstance(value, (int, float)) and -1.5 < float(value) < 1.5:
                    values.append(float(value))
                    periods.append(end.isoformat())
            if len(values) >= minimum and statistics.median(values) > 0.02:
                if kind == "quarter":
                    limitations.append("operating margin history is quarterly; last four-quarter average used as anchor")
                return (
                    values,
                    periods,
                    {"definition": row.get("definition"), "period_kind": kind, "basis": "reported"},
                    limitations,
                    {"margin": _series_freshness(row, cutoff_date, definition_changed=_definition_changed_for(history_data, "operating_margin", row)), "reported_statement_margin": True},
                )
    return [], [], None, limitations, None


def compute_independent_operating_forecast(  # pylint: disable=too-many-branches,too-many-statements
    document: dict,
    *,
    history_data: dict | None = None,
    cache_dir: str | Path | None = None,
    as_of: str | None = None,
    horizon: int = 5,
) -> dict:
    """Compute a guidance-blind forecast using only point-in-time historical operating evidence."""
    resolution = resolve_analytical_cutoff(document if as_of is None else None, as_of=as_of)
    if not resolution.ok:
        return {
            "schema": SCHEMA,
            "available": False,
            "guidance_blind": True,
            "forecast_classification": "insufficient_operating_evidence",
            "is_independent_operating_forecast": False,
            "cutoff_resolution": resolution.as_dict(),
            "refusal": resolution.refusal,
            "limitations": [f"independent forecast refused: {resolution.status}"],
        }
    cutoff_date = resolution.cutoff_date
    base_year, base_revenue, currency, base_source = _base_financials(document, cutoff_date)
    if base_revenue is None:
        base_year, base_revenue, currency, base_source = _base_revenue_from_profile(document, cutoff_date)
    if base_revenue is None:
        return {
            "schema": SCHEMA,
            "available": False,
            "guidance_blind": True,
            "forecast_classification": "insufficient_operating_evidence",
            "is_independent_operating_forecast": False,
            "cutoff_resolution": resolution.as_dict(),
            "refusal": {"code": "base_revenue_unavailable", "detail": "no point-in-time reported revenue base at cutoff; independent forecast refused", "stage": "independent_forecast"},
            "limitations": ["no historical revenue base preceding the forecast horizon"],
        }
    if history_data is None:
        if cache_dir is None:
            return {
                "schema": SCHEMA,
                "available": False,
                "guidance_blind": True,
                "cutoff_resolution": resolution.as_dict(),
                "refusal": {
                    "code": "historical_operating_history_unavailable",
                    "detail": "no operating history or document cache supplied; independent forecast refused",
                    "stage": "independent_forecast",
                },
                "limitations": ["historical operating observations were not acquired"],
            }
        from .operating_history import acquire_operating_history  # pylint: disable=import-outside-toplevel

        history_data = acquire_operating_history(
            document, cache_dir=cache_dir, as_of=cutoff_date.isoformat(), ticker=str((document.get("identity") or {}).get("ticker") or document.get("ticker") or "").lower()
        )
    if not history_data.get("available"):
        return {
            "schema": SCHEMA,
            "available": False,
            "guidance_blind": True,
            "forecast_classification": "insufficient_operating_evidence",
            "is_independent_operating_forecast": False,
            "cutoff_resolution": resolution.as_dict(),
            "base_year": base_year,
            "base_revenue": base_revenue,
            "currency": currency,
            "refusal": {"code": "insufficient_operating_history", "detail": "no multi-period operating observations were acquired at the cutoff", "stage": "independent_forecast"},
            "limitations": history_data.get("limitations") or [],
        }
    diagnostics: list[str] = []
    # The independent forecast must not see observations published after the analytical cutoff,
    # even when a caller supplies an unfiltered history bundle.
    history_data = _point_in_time_history(history_data, cutoff_date)
    candidates: list[dict] = []
    for builder in (
        _candidate_memberships_arpu,
        _candidate_units_price,
        _candidate_airline,
        _candidate_components,
        _candidate_kpi_component,
    ):
        try:
            candidate = builder(history_data, base_revenue, horizon, cutoff_date, diagnostics)
        except Exception as exc:  # pylint: disable=broad-except
            diagnostics.append(f"{builder.__name__} failed: {type(exc).__name__}: {exc}")
            candidate = None
        if candidate is not None and candidate.get("revenue_growth"):
            candidates.append(candidate)
    # Freshness/scope/quality gating happens before candidate ranking; a stale long history cannot
    # beat a fresh, economically supported candidate. Essential stale/discontinued factors disqualify
    # independent operating candidates and are routed to honest historical-trend/reconstruction status.
    eligible = [
        candidate
        for candidate in candidates
        if candidate.get("is_independent_operating_forecast")
        and all(_factor_eligible_for_independent_forecast(factor) for factor in candidate.get("factor_freshness") or [] if factor.get("essential"))
    ]
    rejected_candidates = []
    for candidate in candidates:
        if candidate in eligible:
            continue
        reasons = []
        if not candidate.get("is_independent_operating_forecast"):
            reasons.append(f"classification={candidate.get('forecast_classification')} is not an independent operating forecast")
        for factor in candidate.get("factor_freshness") or []:
            if factor.get("essential") and not _factor_eligible_for_independent_forecast(factor):
                reasons.append(f"essential factor {factor.get('factor')} freshness={factor.get('freshness_status')}")
        rejected_candidates.append(
            {
                "basis_kind": candidate.get("basis_kind"),
                "forecast_classification": candidate.get("forecast_classification"),
                "confidence": candidate.get("confidence"),
                "effective_forecast_evidence_freshness": candidate.get("effective_forecast_evidence_freshness"),
                "reasons": reasons or ["candidate was not selected"],
            }
        )
    fallback = None
    if not eligible:
        fallback = _candidate_historical_revenue_trend(history_data, horizon, cutoff_date, diagnostics)
        if fallback is None:
            return {
                "schema": SCHEMA,
                "available": False,
                "guidance_blind": True,
                "cutoff_resolution": resolution.as_dict(),
                "base_year": base_year,
                "base_revenue": base_revenue,
                "currency": currency,
                "refusal": {
                    "code": "insufficient_operating_evidence",
                    "detail": "no fresh, economically supported independent operating identity or component forecast is available and no historical revenue trend can be constructed",
                    "stage": "independent_forecast",
                },
                "identity_audit": diagnostics,
                "rejected_forecast_candidates": rejected_candidates,
                "limitations": [
                    "no independent operating forecast is claimed; an unsupported factor identity is not accepted merely because its algebra reproduces historical revenue",
                    *diagnostics,
                ],
            }
        chosen = fallback
    else:
        method_rank = {"independently_forecast_factor": 3, "conditional_operating_forecast": 2}
        confidence_rank = {"high": 3, "medium": 2, "low": 1}
        eligible.sort(
            key=lambda row: (
                method_rank.get(row.get("forecast_classification"), 0),
                confidence_rank.get(row.get("confidence"), 0),
                _FRESHNESS_RANK.get(row.get("effective_forecast_evidence_freshness"), -1),
                row.get("scope_reliability") == "high",
                row.get("explained_share_history") or 0.0,
                row.get("growth_observation_count") or 0,
            ),
            reverse=True,
        )
        chosen = eligible[0]
    margins, _margin_periods, margin_meta, margin_limits, margin_freshness = _margin_history(history_data, cutoff_date)
    if margins:
        if margin_meta and margin_meta.get("period_kind") == "quarter" and len(margins) >= 4:
            anchor_values = margins[-4:]
            margin_anchor = sum(anchor_values) / len(anchor_values)
            margin_observed = anchor_values
            path = _damped_level_path([margin_anchor], horizon)
        else:
            margin_observed = margins
            path = _damped_level_path(margins, horizon)
        margin_basis_kind = "reported_financial_margin_trend"
        margin_uncertainty = max(0.005, min(0.08, statistics.pstdev(margins) if len(margins) >= 2 else 0.02))
        margin_freshness_status = _worst_freshness([value.get("freshness_status") for value in (margin_freshness or {}).values() if isinstance(value, dict) and value.get("freshness_status")])
    else:
        fp = document.get("financial_package") or {}
        actuals = (fp.get("company_inputs") or {}).get("actuals") or (document.get("profile") or {}).get("actuals") or {}
        op_inc, rev = actuals.get("operating_income"), actuals.get("revenue")
        if isinstance(op_inc, (int, float)) and isinstance(rev, (int, float)) and rev > 0:
            ratio = float(op_inc) / float(rev)
            path = [ratio] * horizon
            margin_basis_kind = "reported_financial_statement_margin_flat"
            margin_observed = [ratio]
            margin_meta = {"definition": "reported operating income / revenue", "period_kind": "latest_actual", "basis": "reported"}
            margin_uncertainty = 0.02
            margin_limits = ["only one reported margin observation was available; margin is held flat as a low-confidence assumption"]
            margin_freshness_status = "delayed"
        else:
            path = []
            margin_basis_kind = None
            margin_observed = []
            margin_uncertainty = None
            margin_limits = ["no reported operating margin evidence available; margin path refused"]
            margin_freshness_status = "unavailable"
    confidence = chosen.get("confidence")
    if margin_basis_kind and margin_freshness_status in {"stale", "discontinued", "definition_changed", "unavailable"}:
        confidence = "low"
        margin_limits = [
            *margin_limits,
            f"reported operating margin evidence freshness is {margin_freshness_status}; total forecast confidence capped at low",
        ]
    base_end = _parse_date((base_source or {}).get("period_end")) if isinstance(base_source, dict) else None
    joint_end = _parse_date(chosen.get("latest_joint_comparable_period"))
    base_alignment_lag_days = max(0, (base_end - joint_end).days) if base_end and joint_end else None
    if base_alignment_lag_days is not None and base_alignment_lag_days > 180:
        margin_limits = [
            *margin_limits,
            f"latest joint operating-factor period precedes the financial base by {base_alignment_lag_days} days; growth factors are applied to a later base year",
        ]
        if confidence == "high":
            confidence = "medium"
    factor_ages = [int(factor.get("observation_age_days")) for factor in chosen.get("factor_freshness") or [] if isinstance(factor.get("observation_age_days"), (int, float))]
    latest_observation_lag_days = max(factor_ages) if factor_ages else None
    result = {
        "schema": SCHEMA,
        "available": True,
        "guidance_blind": True,
        "frozen_before_guidance": True,
        "is_independent_operating_forecast": bool(chosen.get("is_independent_operating_forecast")),
        "forecast_classification": chosen.get("forecast_classification"),
        "cutoff_resolution": resolution.as_dict(),
        "cutoff": resolution.cutoff.isoformat(),
        "base_year": base_year,
        "base_revenue": base_revenue,
        "base_source": base_source,
        "currency": currency,
        "horizon": int(horizon),
        "forecast_years": [base_year + offset for offset in range(1, horizon + 1)] if base_year else [],
        "basis_kind": chosen["basis_kind"],
        "mechanism": chosen["mechanism"],
        "identity_formula": chosen.get("identity_formula"),
        "economic_perimeter": chosen.get("economic_perimeter"),
        "observations": chosen.get("observations"),
        "historical_reconciliation": chosen.get("historical_reconciliation"),
        "historical_explained_revenue_share": chosen.get("historical_explained_revenue_share"),
        "independently_forecast_revenue_share": chosen.get("independently_forecast_revenue_share"),
        "assumed_or_residual_revenue_share": chosen.get("assumed_or_residual_revenue_share"),
        "unresolved_differences": chosen.get("unresolved_differences"),
        "factor_freshness": chosen.get("factor_freshness"),
        "latest_joint_comparable_period": chosen.get("latest_joint_comparable_period"),
        "effective_forecast_evidence_freshness": chosen.get("effective_forecast_evidence_freshness"),
        "latest_observation_lag_days": latest_observation_lag_days,
        "base_alignment_lag_days": base_alignment_lag_days,
        "identity_audit": diagnostics,
        "rejected_forecast_candidates": rejected_candidates,
        "revenue_growth": chosen["revenue_growth"],
        "operating_margin": path,
        "margin_basis_kind": margin_basis_kind,
        "margin_definition": margin_meta,
        "margin_freshness_status": margin_freshness_status,
        "margin_observed_history": [round(value, 6) for value in margin_observed],
        "margin_uncertainty_band": round(margin_uncertainty, 6) if margin_uncertainty is not None else None,
        "explained_share_history": chosen["explained_share_history"],
        "unexplained_residual_share": chosen["unexplained_residual_share"],
        "observed_growth_rates": chosen["observed_growth_rates"],
        "growth_observation_count": chosen["growth_observation_count"],
        "observation_count": chosen["observation_count"],
        "series_used": chosen["series_used"],
        "confidence": confidence,
        "historical_sample_quality": chosen.get("historical_sample_quality"),
        "scope_reliability": chosen.get("scope_reliability"),
        "forecast_method_reliability": chosen.get("forecast_method_reliability"),
        "reliability": chosen.get("reliability"),
        "uncertainty": {
            **chosen["uncertainty"],
            "operating_margin_low": [round(max(-1.0, value - margin_uncertainty), 6) for value in path] if margin_uncertainty is not None and path else [],
            "operating_margin_high": [round(min(1.0, value + margin_uncertainty), 6) for value in path] if margin_uncertainty is not None and path else [],
        },
        "evidence_ids": chosen["evidence_ids"],
        "source_evidence": chosen.get("source_evidence"),
        "limitations": [*chosen["limitations"], *margin_limits],
        "candidate_count": len(candidates),
        "eligible_candidate_count": len(eligible),
        "candidate_basis_kinds": [row["basis_kind"] for row in candidates],
        "rejected_candidate_notes": diagnostics,
        "input_fingerprint": _fingerprint(
            {
                "base_year": base_year,
                "base_revenue": base_revenue,
                "series": chosen["series_used"],
                "cutoff": resolution.cutoff_date.isoformat(),
                "horizon": horizon,
            }
        ),
    }
    if chosen.get("component_paths"):
        result["component_paths"] = chosen["component_paths"]
    if chosen.get("residual_growth_path"):
        result["residual_growth_path"] = chosen["residual_growth_path"]
    if chosen.get("factor_growth_paths"):
        result["factor_growth_paths"] = chosen["factor_growth_paths"]
    return result


def _guidance_period_info(period: object) -> tuple[str, int | None]:
    text = str(period or "").strip().upper()
    match = re.search(r"(\d{4})", text)
    year = int(match.group(1)) if match else None
    if text.startswith(("Q", "H")) or re.match(r"^[QH]\d", text):
        return "interim", year
    if text.startswith("FY"):
        return "annual", year
    return "other", year


def _normalize_guidance_rate(value: object, unit: object) -> float | None:
    if not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        return None
    amount = float(value)
    unit_text = str(unit or "").strip().lower()
    if unit_text in {"pct", "percent", "%", "percentage"}:
        return amount / 100.0
    if unit_text in {"fraction", "ratio", ""}:
        return amount / 100.0 if abs(amount) > 1.5 else amount
    if unit_text in {"bps", "basis_points"}:
        return amount / 10000.0
    return None


def _revenue_guidance_in_millions(value: object, unit: object) -> float | None:
    if not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        return None
    amount = float(value)
    unit_text = str(unit or "m").strip().lower()
    if unit_text in {"m", "million", "millions"}:
        return amount
    if unit_text in {"bn", "b", "billion", "billions"}:
        return amount * 1000.0
    if unit_text in {"thousand", "thousands", "k"}:
        return amount / 1000.0
    return None


def _management_evidence_assessment(structured_guidance: dict, metric_group: set[str]) -> dict:
    accuracy = structured_guidance.get("historical_accuracy") or {}
    credibility = structured_guidance.get("credibility")
    evaluated = int(accuracy.get("evaluated") or 0)
    relevant_history = []
    for commitment in structured_guidance.get("commitments") or []:
        if str(commitment.get("metric") or "") not in metric_group:
            continue
        if commitment.get("actual") is None and not commitment.get("superseded_by_actual"):
            continue
        outcome = str(commitment.get("benchmark_outcome") or "").lower()
        status = str(commitment.get("status") or "").lower()
        achieved = commitment.get("achieved")
        if outcome in {"within_range", "favourable_beat", "favourable_miss", "below_range", "above_range"}:
            classification = "within_range" if outcome == "within_range" else "conservative_beat" if outcome.startswith("favourable") else "miss"
        elif status == "met" or (achieved is True and not outcome):
            classification = "within_range"
        elif status == "missed" or achieved is False:
            classification = "miss"
        else:
            continue
        relevant_history.append(
            {
                "commitment_id": commitment.get("commitment_id"),
                "metric": commitment.get("metric"),
                "period": commitment.get("period"),
                "classification": classification,
                "benchmark_outcome": commitment.get("benchmark_outcome"),
                "actual": commitment.get("actual"),
                "low": commitment.get("latest_low") if commitment.get("latest_low") is not None else commitment.get("low"),
                "high": commitment.get("latest_high") if commitment.get("latest_high") is not None else commitment.get("high"),
            }
        )
    relevant_hits = sum(1 for row in relevant_history if row["classification"] in {"within_range", "conservative_beat"})
    relevant_misses = sum(1 for row in relevant_history if row["classification"] == "miss")
    conservative_beats = sum(1 for row in relevant_history if row["classification"] == "conservative_beat")
    conservative_bias = conservative_beats >= 2 and conservative_beats > relevant_misses
    if evaluated >= 4 and credibility is not None and float(credibility) >= 0.65 and relevant_misses < max(2, relevant_hits):
        assessment = "validated_reliable"
    elif evaluated >= 4 and credibility is not None and float(credibility) <= 0.50 and not conservative_bias:
        assessment = "validated_weak"
    elif relevant_history:
        assessment = "limited_or_biased_history"
    else:
        assessment = "insufficient"
    return {
        "assessment": assessment,
        "historical_credibility": credibility,
        "overall_evaluated": evaluated,
        "overall_hit_rate": accuracy.get("hit_rate"),
        "relevant_evaluated": len(relevant_history),
        "relevant_hits": relevant_hits,
        "relevant_misses": relevant_misses,
        "conservative_beats": conservative_beats,
        "conservative_bias_observed": conservative_bias,
        "relevant_history": relevant_history,
        "interpretation": (
            "validated reliable management guidance history"
            if assessment == "validated_reliable"
            else "validated weak management guidance history"
            if assessment == "validated_weak"
            else "management revenue guidance has often been conservative (favourably beaten), so low range-hit scores do not by themselves establish over-optimism or unreliability"
            if conservative_bias
            else "insufficient or ambiguous management guidance history; missing evidence is not treated as evidence that the independent forecast is superior"
        ),
    }


def _independent_evidence_assessment(independent: dict) -> dict:
    classification = independent.get("forecast_classification")
    is_independent = bool(independent.get("is_independent_operating_forecast"))
    confidence = independent.get("confidence")
    freshness = independent.get("effective_forecast_evidence_freshness")
    scope = independent.get("scope_reliability")
    sample = independent.get("historical_sample_quality")
    explained = float(independent.get("explained_share_history") or 0.0)
    strong_evidence = all(
        (
            is_independent,
            confidence == "high",
            freshness == "current",
            scope == "high",
            sample == "high",
            explained >= 0.8,
        )
    )
    moderate_evidence = all(
        (
            is_independent,
            confidence in {"high", "medium"},
            freshness in {"current", "delayed"},
            scope in {"high", "medium"},
            explained >= 0.6,
        )
    )
    if strong_evidence:
        strength = "strong"
    elif moderate_evidence:
        strength = "moderate"
    else:
        strength = "weak"
    return {
        "strength": strength,
        "is_independent_operating_forecast": is_independent,
        "forecast_classification": classification,
        "confidence": confidence,
        "effective_forecast_evidence_freshness": freshness,
        "scope_reliability": scope,
        "historical_sample_quality": sample,
        "explained_share_history": explained,
    }


def _reconciliation_outcome(
    *,
    absolute_difference: float,
    tolerance: float,
    management: dict,
    independent_assessment: dict,
) -> tuple[str, str]:
    if absolute_difference <= tolerance:
        return "independently_corroborated", "independent forecast and management guidance agree within tolerance"
    management_status = management.get("assessment")
    independent_strength = independent_assessment.get("strength")
    if management_status == "validated_weak" and independent_strength == "strong":
        return (
            "independent_forecast_more_credible",
            "management has a validated weak guidance history while the independent forecast is fresh, well-scoped and strongly evidenced; the disagreement is retained rather than averaged",
        )
    if management_status == "validated_reliable" and independent_strength != "strong":
        return (
            "guidance_more_credible",
            "management has a validated reliable guidance history and the independent evidence is weaker; guidance is recommended for explicit review but is not automatically adopted",
        )
    if management_status in {"validated_reliable", "validated_weak"} and independent_strength == "strong":
        return (
            "unresolved_disagreement",
            "both the independent forecast and management guidance have material evidentiary support; neither side automatically dominates, so the disagreement is retained without averaging",
        )
    return (
        "unresolved_disagreement",
        (
            "material disagreement without validated evidence that either side is superior; missing or ambiguous management evidence "
            "is not treated as independent-forecast superiority, and no automatic averaging or adoption is performed"
        ),
    )


def reconcile_independent_with_guidance(  # pylint: disable=too-many-locals,too-many-branches,too-many-statements
    independent: dict | None,
    structured_guidance: dict | None,
    *,
    tolerance_growth: float = 0.02,
    tolerance_margin: float = 0.01,
) -> dict:
    """Compare frozen independent assumptions against management guidance without forcing agreement."""
    if not isinstance(independent, dict) or not independent.get("available"):
        return {
            "available": False,
            "outcome": "insufficient_evidence",
            "outcomes": ["insufficient_evidence"],
            "reason": "no independent operating forecast is available; guidance cannot be judged against an independent view",
            "rows": [],
            "adopted": "none",
        }
    guidance = structured_guidance if isinstance(structured_guidance, dict) else {}
    commitments = guidance.get("commitments") or []
    forecast_years = independent.get("forecast_years") or []
    first_year = forecast_years[0] if forecast_years else None
    target_period = f"FY{first_year}" if first_year else None
    base_year = independent.get("base_year")
    base_revenue = float(independent.get("base_revenue") or 0.0)
    independent_currency = independent.get("currency")
    accuracy = guidance.get("historical_accuracy") or {}
    eval_count = int(accuracy.get("evaluated") or 0)
    comparable_change_types = {None, "level", "growth_reported"}

    def _base_row(assumption: str, independent_value: object, independent_basis: object, default_reason: str) -> dict:
        return {
            "assumption": assumption,
            "period": target_period,
            "independent_forecast": independent_value,
            "independent_basis": independent_basis,
            "management_guidance": None,
            "management_guidance_low": None,
            "management_guidance_high": None,
            "management_guidance_measure": None,
            "management_guidance_level_midpoint": None,
            "guidance_period": None,
            "guidance_basis": None,
            "guidance_accounting_basis": None,
            "guidance_published": None,
            "guidance_source_excerpt": None,
            "basis": f"independent: {independent_basis}",
            "historical_management_accuracy": accuracy.get("hit_rate"),
            "historical_evaluation_count": eval_count,
            "management_revisions": [],
            "evidence_supporting_management": [],
            "evidence_contradicting_management": [],
            "outcome": "insufficient_evidence",
            "adopted_assumption": independent_value,
            "recommended_assumption": independent_value,
            "adoption_status": "independent_default",
            "manual_review_required": False,
            "reason": default_reason,
        }

    def _eligible(commitment: dict) -> bool:
        if (commitment.get("change_type") or None) not in comparable_change_types:
            return False
        if commitment.get("midpoint") is None:
            return False
        if commitment.get("superseded_by_actual") or commitment.get("abandoned"):
            return False
        return str(commitment.get("status") or "").lower() not in {"superseded", "abandoned", "realised", "expired"}

    def _accounting_compatible(commitment: dict) -> bool:
        return str(commitment.get("accounting_basis") or "reported").lower() in {"reported", "gaap", "ifrs", ""}

    def _basis_reported(commitment: dict) -> bool:
        return str(commitment.get("basis") or "reported").lower() in {"reported", "yoy", ""}

    def _currency_compatible(commitment: dict) -> bool:
        currency = commitment.get("currency")
        if not currency or not independent_currency:
            return True
        return str(currency).upper() == str(independent_currency).upper()

    def _sort_target_candidates(candidates: list[tuple[dict, float]]) -> list[tuple[dict, float]]:
        return sorted(
            candidates,
            key=lambda item: (
                str(item[0].get("published") or ""),
                str(item[0].get("basis") or "reported").lower() in {"reported", "yoy", ""},
                item[0].get("change_type") in {"growth_reported", None},
                float(item[0].get("midpoint") or 0),
            ),
            reverse=True,
        )

    def _non_target_period_guidance(metric_group: set[str]) -> tuple[dict | None, str | None]:
        """Latest annual base-year or interim target-year guidance, ignoring historical expiries."""
        target_interim = []
        base_interim = []
        base_annual = []
        for commitment in commitments:
            if str(commitment.get("metric") or "") not in metric_group or not _eligible(commitment):
                continue
            period_kind, year = _guidance_period_info(commitment.get("period"))
            if year is None:
                continue
            if first_year is not None and year == first_year and period_kind == "interim":
                target_interim.append(commitment)
            elif base_year is not None and year == base_year and period_kind == "interim":
                base_interim.append(commitment)
            elif base_year is not None and year == base_year and period_kind == "annual":
                base_annual.append(commitment)
        pool = target_interim or base_annual or base_interim
        if not pool:
            return None, None
        pool.sort(key=lambda row: (int(_guidance_period_info(row.get("period"))[1] or 0), str(row.get("published") or "")), reverse=True)
        example = pool[0]
        period_kind, year = _guidance_period_info(example.get("period"))
        if first_year is not None and year == first_year and period_kind == "interim":
            return (
                example,
                (
                    f"only quarterly/interim guidance ({example.get('period')}) is available for the target forecast year FY{first_year}; "
                    "interim guidance is not directly comparable to the annual independent forecast"
                ),
            )
        if base_year is not None and year == base_year:
            return (
                example,
                (
                    f"management guidance is for {example.get('period')} (base year {base_year}); annual guidance is already partially "
                    f"represented in the TTM/current base period and is not comparable to forecast FY{first_year}"
                ),
            )
        return None, None

    def _attach_guidance(row: dict, commitment: dict, *, value: float, low: object, high: object, measure: str) -> None:
        row.update(
            {
                "period": commitment.get("period") or target_period,
                "management_guidance": round(value, 6),
                "management_guidance_low": low,
                "management_guidance_high": high,
                "management_guidance_measure": measure,
                "guidance_period": commitment.get("period"),
                "guidance_basis": commitment.get("basis"),
                "guidance_accounting_basis": commitment.get("accounting_basis") or "reported",
                "guidance_published": commitment.get("published"),
                "guidance_source_excerpt": commitment.get("source_excerpt"),
                "guidance_currency": commitment.get("currency"),
                "management_revisions": [
                    {
                        "date": revision.get("date"),
                        "low": revision.get("low"),
                        "high": revision.get("high"),
                        "excerpt": revision.get("excerpt"),
                    }
                    for revision in commitment.get("revisions") or []
                ],
                "evidence_supporting_management": list(commitment.get("source_evidence_ids") or []),
            }
        )

    def _finalize_reconciliation_row(
        row: dict,
        *,
        absolute_difference: float,
        tolerance: float,
        management: dict,
        independent_assessment: dict,
    ) -> None:
        outcome, reason = _reconciliation_outcome(
            absolute_difference=absolute_difference,
            tolerance=tolerance,
            management=management,
            independent_assessment=independent_assessment,
        )
        row["outcome"] = outcome
        row["reason"] = reason
        row["manual_review_required"] = outcome in {"guidance_more_credible", "unresolved_disagreement"}
        if outcome == "guidance_more_credible":
            row["recommended_assumption"] = row.get("management_guidance")
            row["adoption_status"] = "guidance_recommended_requires_explicit_review"
            row["adopted_assumption"] = row.get("independent_forecast")
            row["reason"] = reason + "; independent forecast remains the policy default until explicitly reviewed"
        else:
            row["recommended_assumption"] = row.get("independent_forecast")
            row["adoption_status"] = "independent_default"
            row["adopted_assumption"] = row.get("independent_forecast")
        if outcome == "independently_corroborated":
            row["evidence_contradicting_management"] = []
        else:
            row["evidence_contradicting_management"] = list(independent.get("evidence_ids") or [])
        row["management_evidence_assessment"] = management
        row["independent_evidence_assessment"] = independent_assessment

    def _economic_explanation(row: dict, assumption: str) -> str:
        management_value = row.get("management_guidance")
        independent_value = row.get("independent_forecast")
        if not isinstance(management_value, (int, float)) or not isinstance(independent_value, (int, float)):
            return "No numerical discrepancy is available for an economic comparison."
        direction = "lower" if float(management_value) < float(independent_value) else "higher"
        if assumption == "revenue_growth_year1":
            return (
                f"Management guidance implies {direction} year-1 growth than the independent historical operating evidence "
                f"({float(management_value):.2%} versus {float(independent_value):.2%}). The independent forecast cannot use forward "
                "management information and extrapolates observed component/factor trends. A lower guided rate can reflect expected "
                "deceleration, a base-period effect such as an extra fiscal week/quarter already in the base, portfolio or ARR/RPO "
                "mix shifts, currency/scope differences, or conservatism; a higher guided rate can reflect new capacity, pricing, "
                "mix, acquisitions or a rebound not yet in trailing evidence. Reported-basis and period alignment were checked before "
                "comparison; no mechanical averaging or automatic guidance adoption is applied."
            )
        return (
            f"Management guidance implies a {direction} operating margin than the reported-statement independent margin "
            f"({float(management_value):.2%} versus {float(independent_value):.2%}). Differences may reflect cost timing, mix, "
            "restructuring, stock-based compensation or accounting-basis choices; only like-for-like reported guidance is compared directly."
        )

    revenue_row = _base_row(
        "revenue_growth_year1",
        independent.get("revenue_growth", [None])[0],
        independent.get("basis_kind"),
        "no comparable forward revenue assumption at the forecast year",
    )
    margin_row = _base_row(
        "operating_margin_year1",
        independent.get("operating_margin", [None])[0],
        independent.get("margin_basis_kind"),
        "no comparable reported operating-margin guidance at the forecast year",
    )

    revenue_management = _management_evidence_assessment(guidance, {"revenue", "revenue_growth"})
    margin_management = _management_evidence_assessment(guidance, {"operating_margin"})
    independent_assessment = _independent_evidence_assessment(independent)

    # ----- Revenue guidance reconciliation -----
    revenue_candidates: list[tuple[dict, float]] = []
    revenue_incompatible: list[tuple[dict, str]] = []
    if first_year is not None:
        for commitment in commitments:
            metric = str(commitment.get("metric") or "")
            if metric not in {"revenue", "revenue_growth"}:
                continue
            period_kind, year = _guidance_period_info(commitment.get("period"))
            if period_kind != "annual" or year != first_year:
                continue
            if not _eligible(commitment):
                continue
            if not _accounting_compatible(commitment):
                revenue_incompatible.append((commitment, "management revenue guidance is adjusted/non-GAAP while the independent forecast uses reported statements"))
                continue
            if not _currency_compatible(commitment):
                revenue_incompatible.append((commitment, "management revenue guidance currency differs from the independent forecast reporting currency"))
                continue
            if not _basis_reported(commitment):
                revenue_incompatible.append((commitment, "management revenue growth guidance is FX-neutral/constant-currency, not comparable to the reported-currency independent forecast"))
                continue
            if metric == "revenue_growth":
                midpoint = _normalize_guidance_rate(commitment.get("midpoint"), commitment.get("unit"))
                low = _normalize_guidance_rate(commitment.get("low"), commitment.get("unit"))
                high = _normalize_guidance_rate(commitment.get("high"), commitment.get("unit"))
                if midpoint is None:
                    continue
                revenue_candidates.append((commitment, midpoint))
            else:
                midpoint_m = _revenue_guidance_in_millions(commitment.get("midpoint"), commitment.get("unit"))
                low_m = _revenue_guidance_in_millions(commitment.get("low"), commitment.get("unit"))
                high_m = _revenue_guidance_in_millions(commitment.get("high"), commitment.get("unit"))
                if midpoint_m is None or base_revenue <= 0:
                    if midpoint_m is not None:
                        revenue_incompatible.append((commitment, "revenue-level guidance cannot be converted to growth because the independent base revenue is unavailable"))
                    continue
                revenue_candidates.append((commitment, midpoint_m / base_revenue - 1.0))

    if first_year is not None and base_year is not None and first_year <= base_year:
        revenue_row.update(
            {
                "outcome": "incompatible_basis",
                "reason": f"guided period FY{first_year} does not follow the reported base year {base_year}; annual guidance is already partially represented in the baseline or stale",
            }
        )
    elif revenue_candidates:
        revenue_candidates = _sort_target_candidates(revenue_candidates)
        chosen_commitment, guidance_value = revenue_candidates[0]
        independent_value = independent.get("revenue_growth", [None])[0]
        if chosen_commitment.get("metric") == "revenue":
            midpoint_m = _revenue_guidance_in_millions(chosen_commitment.get("midpoint"), chosen_commitment.get("unit")) or 0.0
            low_m = _revenue_guidance_in_millions(chosen_commitment.get("low"), chosen_commitment.get("unit"))
            high_m = _revenue_guidance_in_millions(chosen_commitment.get("high"), chosen_commitment.get("unit"))
            low = (low_m / base_revenue - 1.0) if low_m is not None and base_revenue > 0 else None
            high = (high_m / base_revenue - 1.0) if high_m is not None and base_revenue > 0 else None
            measure = "revenue_level_converted_using_independent_base_revenue"
            _attach_guidance(revenue_row, chosen_commitment, value=guidance_value, low=low, high=high, measure=measure)
            revenue_row["management_guidance_level_midpoint"] = chosen_commitment.get("midpoint")
            revenue_row["base_revenue_used_for_conversion"] = base_revenue
        else:
            low = _normalize_guidance_rate(chosen_commitment.get("low"), chosen_commitment.get("unit"))
            high = _normalize_guidance_rate(chosen_commitment.get("high"), chosen_commitment.get("unit"))
            _attach_guidance(revenue_row, chosen_commitment, value=guidance_value, low=low, high=high, measure="revenue_growth")
        if isinstance(independent_value, (int, float)):
            diff = float(guidance_value) - float(independent_value)
            revenue_row["difference_absolute"] = round(diff, 6)
            revenue_row["difference_relative"] = round(diff / abs(float(independent_value)), 4) if float(independent_value) else None
            _finalize_reconciliation_row(
                revenue_row,
                absolute_difference=abs(diff),
                tolerance=tolerance_growth,
                management=revenue_management,
                independent_assessment=independent_assessment,
            )
            revenue_row["economic_explanation_of_discrepancy"] = _economic_explanation(revenue_row, "revenue_growth_year1")
    elif revenue_incompatible:
        example, reason = revenue_incompatible[0]
        revenue_row.update(
            {
                "management_guidance": example.get("midpoint"),
                "guidance_period": example.get("period"),
                "guidance_basis": example.get("basis"),
                "guidance_accounting_basis": example.get("accounting_basis"),
                "outcome": "incompatible_basis",
                "reason": reason,
            }
        )
    else:
        example, reason = _non_target_period_guidance({"revenue", "revenue_growth"})
        if example is not None and reason:
            revenue_row.update(
                {
                    "management_guidance": example.get("midpoint"),
                    "guidance_period": example.get("period"),
                    "guidance_basis": example.get("basis"),
                    "guidance_accounting_basis": example.get("accounting_basis"),
                    "outcome": "incompatible_basis",
                    "reason": reason,
                }
            )
    rows = [revenue_row]

    # ----- Operating margin reconciliation -----
    margin_candidates: list[tuple[dict, float]] = []
    margin_incompatible: list[tuple[dict, str]] = []
    if first_year is not None:
        for commitment in commitments:
            if str(commitment.get("metric") or "") != "operating_margin":
                continue
            period_kind, year = _guidance_period_info(commitment.get("period"))
            if period_kind != "annual" or year != first_year or not _eligible(commitment):
                continue
            if not _accounting_compatible(commitment):
                margin_incompatible.append(
                    (commitment, "management operating-margin guidance is non-GAAP/adjusted while the independent margin is based on reported statements; not compared directly")
                )
                continue
            if not _currency_compatible(commitment):
                margin_incompatible.append((commitment, "management operating-margin guidance currency differs from the independent forecast reporting currency"))
                continue
            if not _basis_reported(commitment):
                margin_incompatible.append((commitment, "management operating-margin guidance uses a non-reported basis"))
                continue
            midpoint = _normalize_guidance_rate(commitment.get("midpoint"), commitment.get("unit"))
            if midpoint is not None:
                margin_candidates.append((commitment, midpoint))
    if margin_candidates:
        margin_candidates = _sort_target_candidates(margin_candidates)
        chosen_commitment, guidance_value = margin_candidates[0]
        low = _normalize_guidance_rate(chosen_commitment.get("low"), chosen_commitment.get("unit"))
        high = _normalize_guidance_rate(chosen_commitment.get("high"), chosen_commitment.get("unit"))
        _attach_guidance(margin_row, chosen_commitment, value=guidance_value, low=low, high=high, measure="operating_margin")
        independent_value = independent.get("operating_margin", [None])[0]
        if isinstance(independent_value, (int, float)):
            diff = float(guidance_value) - float(independent_value)
            margin_row["difference_absolute"] = round(diff, 6)
            margin_row["difference_relative"] = round(diff / abs(float(independent_value)), 4) if float(independent_value) else None
            _finalize_reconciliation_row(
                margin_row,
                absolute_difference=abs(diff),
                tolerance=tolerance_margin,
                management=margin_management,
                independent_assessment=independent_assessment,
            )
            margin_row["economic_explanation_of_discrepancy"] = _economic_explanation(margin_row, "operating_margin_year1")
    elif margin_incompatible:
        example, reason = margin_incompatible[0]
        margin_row.update(
            {
                "management_guidance": example.get("midpoint"),
                "guidance_period": example.get("period"),
                "guidance_basis": example.get("accounting_basis"),
                "outcome": "incompatible_basis",
                "reason": reason,
            }
        )
    else:
        gross_margin = []
        if first_year is not None:
            gross_margin = [
                commitment
                for commitment in commitments
                if commitment.get("metric") == "gross_margin" and _guidance_period_info(commitment.get("period")) == ("annual", first_year) and _eligible(commitment)
            ]
        if gross_margin:
            margin_row.update(
                {
                    "management_guidance": gross_margin[0].get("midpoint"),
                    "guidance_period": gross_margin[0].get("period"),
                    "management_guidance_measure": "gross_margin (not comparable to operating_margin)",
                    "outcome": "incompatible_basis",
                    "reason": "only gross-margin guidance is available; gross margin is not comparable to the independent operating margin assumption",
                }
            )
        else:
            example, reason = _non_target_period_guidance({"operating_margin"})
            if example is not None and reason:
                margin_row.update(
                    {
                        "management_guidance": example.get("midpoint"),
                        "guidance_period": example.get("period"),
                        "guidance_basis": example.get("basis"),
                        "guidance_accounting_basis": example.get("accounting_basis"),
                        "outcome": "incompatible_basis",
                        "reason": reason,
                    }
                )
    rows.append(margin_row)

    outcomes = [row["outcome"] for row in rows]
    disagreement_outcomes = {"independent_forecast_more_credible", "unresolved_disagreement", "guidance_more_credible"}
    material_disagreement = any(outcome in disagreement_outcomes for outcome in outcomes)
    material_unresolved_disagreement = "unresolved_disagreement" in outcomes
    manual_review_required = any(bool(row.get("manual_review_required")) for row in rows)
    return {
        "available": True,
        "independent_basis_kind": independent.get("basis_kind"),
        "guidance_used_in_independent_forecast": False,
        "rows": rows,
        "outcomes": sorted(set(outcomes)),
        "material_disagreement": material_disagreement,
        "material_unresolved_disagreement": material_unresolved_disagreement,
        "manual_review_required": manual_review_required,
        "uncertainty_recommendation": "widen scenario/uncertainty ranges and preserve competing interpretations"
        if material_disagreement
        else "guidance and independent assumptions are compatible or incomparable",
        "adopted_assumption_policy": "independent forecast remains the default; management guidance never automatically replaces it; mechanical averaging is forbidden",
        "guidance_adoption_policy": "guidance_more_credible is a recommendation requiring explicit review, never an automatic replacement of the independent forecast",
        "summary": {
            "corroborated": sum(1 for row in rows if row["outcome"] == "independently_corroborated"),
            "disagreements": sum(1 for row in rows if row["outcome"] in disagreement_outcomes),
            "incompatible": sum(1 for row in rows if row["outcome"] == "incompatible_basis"),
            "insufficient": sum(1 for row in rows if row["outcome"] == "insufficient_evidence"),
        },
        "evidence_supporting_management": sorted({eid for row in rows for eid in row.get("evidence_supporting_management") or []}),
        "evidence_contradicting_management": sorted({eid for row in rows for eid in row.get("evidence_contradicting_management") or []}),
        "historical_accuracy": accuracy,
        "management_credibility": guidance.get("credibility"),
        "management_evidence_assessment": {
            "revenue_growth_year1": revenue_management,
            "operating_margin_year1": margin_management,
        },
        "independent_evidence_assessment": independent_assessment,
        "sample_size": eval_count,
        "limitations": [
            "management credibility is not authoritative when fewer than four comparable commitments are evaluated"
            if eval_count < 4
            else "credibility reflects only comparable evaluated commitments; revisions/external shocks are in the promise ledger",
            "missing or low-sample management evidence never by itself implies that the independent forecast is superior",
            "guidance is never mechanically averaged with the independent forecast and is never adopted automatically",
        ],
    }
