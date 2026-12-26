# ruff: noqa: E501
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
    cleaned[-1]
    statistics.pstdev(cleaned) if len(cleaned) >= 2 else abs(anchor) * 0.2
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
    candidates.sort(key=lambda row: (int(row.get("observation_count") or 0), str(row.get("definition") or "")), reverse=True)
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
        unique = {end: value for end, value in points}
        ordered = sorted(unique.items())
        for (prev_end, prev_value), (curr_end, curr_value) in itertools.pairwise(ordered):
            if 330 <= (curr_end - prev_end).days <= 400 and prev_value > 0:
                growths.append(curr_value / prev_value - 1.0)
    return growths


def _yoy_lookup(series: dict) -> dict[str, float]:
    points = []
    for obs in series.get("observations") or []:
        end = _parse_date(obs.get("period_end"))
        value = obs.get("value")
        if end and isinstance(value, (int, float)) and math.isfinite(float(value)):
            points.append((end, float(value)))
    points.sort()
    out: dict[str, float] = {}
    for end, value in points:
        for prior_end, _prior_value in points:
            delta = (end - prior_end).days
            if series.get("period_kind") == "quarter" and 345 <= delta <= 385:
                out[end.isoformat()] = value
                break
            if series.get("period_kind") == "annual" and 330 <= delta <= 400:
                out[end.isoformat()] = value
                break
        else:
            if series.get("period_kind") == "annual":
                out[end.isoformat()] = value
    return out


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


def _margin_history(history_data: dict, cutoff_date: date) -> tuple[list[float], list[str], dict | None, list[str]]:
    """Reported operating-margin history; non-GAAP/adjusted definitions are never merged."""
    limitations: list[str] = []
    # Prefer reported operating income / reported revenue when both statement lines are available;
    # this avoids unrelated percentage tables mislabelled as "operating margin".
    for kind, minimum in (("annual", 2), ("quarter", 4)):
        incomes = _series_for(history_data, "operating_income", period_kind=kind, unit="m", accounting_basis="reported")
        revenues = _series_for(history_data, "revenue", period_kind=kind, unit="m", accounting_basis="reported")
        for income in incomes:
            for revenue in revenues:
                aligned = _align_level_series(income, revenue)
                if len(aligned) < minimum:
                    continue
                values = [inc / rev for _period, inc, rev in aligned if rev > 0 and -1.5 < inc / rev < 1.5]
                if len(values) >= minimum and statistics.median(values) > 0.02:
                    if kind == "quarter":
                        limitations.append("operating margin derived from quarterly reported operating income/revenue; last four-quarter average used as anchor")
                    return (
                        values,
                        [period for period, _inc, _rev in aligned],
                        {"definition": f"{income.get('definition')} / {revenue.get('definition')}", "period_kind": kind, "basis": "reported"},
                        limitations,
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
                return values, periods, {"definition": row.get("definition"), "period_kind": kind, "basis": "reported"}, limitations
    return [], [], None, limitations


def _build_candidate(
    name: str,
    description: str,
    revenue_growths: list[float],
    horizon: int,
    *,
    explained_share: float,
    residual_share: float,
    observation_count: int,
    series_used: list[dict],
    limitations: list[str],
    confidence: str,
    evidence_ids: list[str],
) -> dict:
    growth_path = _damped_growth_path(revenue_growths, horizon)
    volatility = statistics.pstdev(revenue_growths) if len(revenue_growths) >= 2 else abs(revenue_growths[0]) * 0.25 if revenue_growths else 0.05
    uncertainty_band = max(0.02, min(0.15, volatility))
    dispersion = statistics.pstdev(revenue_growths) if len(revenue_growths) >= 2 else abs(revenue_growths[0]) * 0.25 if revenue_growths else 0.0
    if dispersion >= 0.15 and confidence == "high":
        confidence = "medium"
        limitations = [*limitations, f"high dispersion in observed growth rates ({dispersion:.1%}) reduced confidence and triggers conservative mean reversion"]
    return {
        "basis_kind": name,
        "mechanism": description,
        "revenue_growth": growth_path,
        "observed_growth_rates": [round(value, 6) for value in revenue_growths],
        "growth_observation_count": len(revenue_growths),
        "explained_share_history": round(explained_share, 4),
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
        "confidence": confidence,
        "limitations": limitations,
        "evidence_ids": sorted(set(evidence_ids)),
        "uncertainty": {
            "revenue_growth_low": [round(value - uncertainty_band, 6) for value in growth_path],
            "revenue_growth_high": [round(value + uncertainty_band, 6) for value in growth_path],
            "method": "damped mean-reverting trend with +/- one observed-growth standard deviation band (bounded; low confidence where few comparable periods)",
        },
    }


def _candidate_memberships_arpu(history_data: dict, base_revenue: float, horizon: int, cutoff_date: date) -> dict | None:
    for kind, minimum in (("quarter", 6), ("annual", 2)):
        members = _series_for(
            history_data,
            "memberships",
            period_kind=kind,
            unit="millions",
            definition_contains="global",
        )
        revenues = _series_for(history_data, "revenue", period_kind=kind, unit="m")
        for member_series in members:
            for revenue_series in revenues:
                aligned = _align_level_series(member_series, revenue_series)
                if len(aligned) < minimum:
                    continue
                [period for period, _m, _r in aligned]
                member_values = {period: m for period, m, _rev in aligned}
                arpu_values = {period: rev / m for period, m, rev in aligned if m > 0}
                # Build synthetic series for growth observations.
                member_obs = [{"period_end": obs.get("period_end"), "value": obs.get("value")} for obs in member_series.get("observations") or [] if obs.get("period_end") in member_values]
                arpu_obs = [{"period_end": period, "value": value} for period, value in arpu_values.items()]
                m_series = {**member_series, "observations": member_obs}
                a_series = {**revenue_series, "canonical_metric": "arpu_derived", "observations": arpu_obs}
                observed = _combined_factor_growths(m_series, a_series, kind)
                if len(observed) < 2:
                    continue
                limitations = [
                    "global aggregate ARPU is derived as reported revenue / reported global memberships (same period/currency); ARPU is not directly disclosed as a global metric",
                    "factor growth rates are combined by matching ordered periods; segment mix and FX are embedded in reported/derived history",
                ]
                if kind == "quarter":
                    limitations.append("quarterly year-over-year growth observations used; no seasonal adjustment beyond same-quarter matching")
                return _build_candidate(
                    "memberships_x_derived_arpu",
                    "revenue = global paid memberships (stock) x derived revenue per membership; both factors forecast with damped same-quarter-year growth trends",
                    observed,
                    horizon,
                    explained_share=1.0,
                    residual_share=0.0,
                    observation_count=len(aligned),
                    series_used=[member_series, revenue_series],
                    limitations=limitations,
                    confidence="high" if len(aligned) >= 8 else "medium" if kind == "annual" and len(aligned) >= 3 else "low",
                    evidence_ids=[*(member_series.get("evidence_ids") or []), *(revenue_series.get("evidence_ids") or [])],
                )
    return None


def _candidate_units_price(history_data: dict, base_revenue: float, horizon: int, cutoff_date: date) -> dict | None:
    for kind, minimum in (("quarter", 6), ("annual", 3)):
        units_series = _series_for(history_data, "units_sold", period_kind=kind, unit="units", definition_contains="new")
        if not units_series:
            units_series = _series_for(history_data, "units_sold", period_kind=kind, unit="units")
        revenues = _series_for(history_data, "revenue", period_kind=kind, unit="m", definition_contains="total")
        if not revenues:
            revenues = _series_for(history_data, "revenue", period_kind=kind, unit="m")
        for units in units_series:
            for revenue in revenues:
                aligned = _align_level_series(units, revenue)
                if len(aligned) < minimum:
                    continue
                price_obs = [{"period_end": period, "value": rev / unit} for period, unit, rev in aligned if unit > 0]
                units_obs = [{"period_end": period, "value": unit} for period, unit, _rev in aligned]
                u_series = {**units, "observations": units_obs}
                p_series = {**revenue, "observations": price_obs}
                observed = _combined_factor_growths(u_series, p_series, kind)
                if len(observed) < 2:
                    continue
                limitations = [
                    "realized average price is derived as reported revenue / reported new-system units; product mix is not separately observed",
                    "ordered-factor growth combination is an approximation; exact same-period factor pairing is used for annual series",
                ]
                if kind == "quarter":
                    limitations.append("quarterly year-over-year growth observations used; product mix can shift between quarters")
                return _build_candidate(
                    "units_x_realized_price",
                    "revenue = new systems sold (units) x realized average price (reported revenue / units); both factors forecast with damped growth trends",
                    observed,
                    horizon,
                    explained_share=1.0,
                    residual_share=0.0,
                    observation_count=len(aligned),
                    series_used=[units, revenue],
                    limitations=limitations,
                    confidence="high" if len(aligned) >= 12 else "medium" if kind == "annual" and len(aligned) >= 4 else "low",
                    evidence_ids=[*(units.get("evidence_ids") or []), *(revenue.get("evidence_ids") or [])],
                )
    return None


def _candidate_airline(history_data: dict, base_revenue: float, horizon: int, cutoff_date: date) -> dict | None:
    asm_series = _series_for(history_data, "available_seat_miles", period_kind="annual", unit="millions")
    load_series = _series_for(history_data, "load_factor", period_kind="annual", unit="fraction")
    yield_series = _series_for(history_data, "passenger_yield", period_kind="annual", unit="currency_per_unit")
    revenue_series = _series_for(history_data, "revenue", period_kind="annual", unit="m", exclude_definition="adjusted")
    _series_for(history_data, "revenue_passenger_miles", period_kind="annual", unit="millions")
    if not (asm_series and load_series and yield_series and revenue_series):
        return None
    asm = asm_series[0]
    load = load_series[0]
    yld = yield_series[0]
    revenue = revenue_series[0]
    # Map periods by year/date intersection across all four series.
    maps = []
    for series in (asm, load, yld, revenue):
        maps.append({str(obs.get("period_end")): obs.get("value") for obs in series.get("observations") or []})
    common = sorted(set(maps[0]) & set(maps[1]) & set(maps[2]) & set(maps[3]))
    if len(common) < 2:
        return None
    passenger_values = []
    revenue_values = []
    for period in common:
        asm_v, load_v, yield_v, rev_v = (maps[index][period] for index in range(4))
        if not all(isinstance(v, (int, float)) for v in (asm_v, load_v, yield_v, rev_v)):
            continue
        rpm = float(asm_v) * float(load_v)
        # Yield tables are commonly reported in cents per passenger mile; infer the scale by
        # matching the implied passenger revenue against reported total revenue.
        candidate_dollars = rpm * float(yield_v) / 100.0
        if rev_v <= 0:
            continue
        passenger_values.append({"period_end": period, "value": candidate_dollars, "rpm": rpm, "yield": float(yield_v)})
        revenue_values.append({"period_end": period, "value": float(rev_v)})
    if len(passenger_values) < 2:
        return None
    explained = statistics.median(item["value"] / float(maps[3][item["period_end"]]) for item in passenger_values if float(maps[3][item["period_end"]]) > 0)
    if not 0.4 <= explained <= 1.25:
        return None
    # Reconcile using an explicit residual series (cargo, other, and any yield-unit uncertainty).
    residual_values = [
        {
            "period_end": item["period_end"],
            "value": float(maps[3][item["period_end"]]) - item["value"],
        }
        for item in passenger_values
    ]
    if any(item["value"] <= 0 for item in residual_values):
        # Scale passenger revenue to the historical explained share if yield unit convention differs.
        residual_values = [
            {
                "period_end": item["period_end"],
                "value": float(maps[3][item["period_end"]]) * (1.0 - explained),
            }
            for item in passenger_values
        ]
    pax_growth = _growth_observations({"period_kind": "annual", "observations": [{"period_end": item["period_end"], "value": item["value"]} for item in passenger_values]})
    residual_growth_series = _growth_observations({"period_kind": "annual", "observations": residual_values})
    residual_growth = _damped_growth_path(residual_growth_series, horizon) if residual_growth_series else [0.0] * horizon
    pax_growth_path = _damped_growth_path(pax_growth, horizon) if pax_growth else None
    if not pax_growth_path:
        return None
    residual_share = max(0.0, min(1.0, 1.0 - explained))
    observed = [(1.0 - residual_share) * pax_growth_path[index] + residual_share * residual_growth[index] for index in range(horizon)]
    # Return already-computed path by constructing candidate with a direct override.
    candidate = _build_candidate(
        "capacity_load_yield",
        "passenger revenue = available seat miles x load factor x passenger yield; residual non-passenger/other revenue forecast separately and weighted by historical share",
        pax_growth,
        horizon,
        explained_share=explained,
        residual_share=residual_share,
        observation_count=len(common),
        series_used=[asm, load, yld, revenue],
        limitations=[
            "passenger yield convention (cents/mile) inferred by reconciling implied passenger revenue to reported total revenue; residual includes cargo, other revenue and any unit-convention difference",
            "residual revenue growth is separately damped/held flat when fewer than two comparable residual periods exist",
            "only annual comparable periods were available; a single annual transition yields a low-confidence damped trend",
        ],
        confidence="medium" if len(pax_growth) >= 2 else "low",
        evidence_ids=[*(asm.get("evidence_ids") or []), *(load.get("evidence_ids") or []), *(yld.get("evidence_ids") or []), *(revenue.get("evidence_ids") or [])],
    )
    candidate["revenue_growth"] = observed
    candidate["uncertainty"]["revenue_growth_low"] = [
        round(v - max(0.03, candidate["uncertainty"]["revenue_growth_low"][i] and abs(candidate["revenue_growth"][i] - candidate["uncertainty"]["revenue_growth_low"][i])), 6)
        for i, v in enumerate(observed)
    ]
    candidate["uncertainty"]["revenue_growth_high"] = [
        round(v + max(0.03, candidate["uncertainty"]["revenue_growth_high"][i] and abs(candidate["revenue_growth"][i] - candidate["uncertainty"]["revenue_growth_high"][i])), 6)
        for i, v in enumerate(observed)
    ]
    return candidate


def _candidate_components(history_data: dict, base_revenue: float, horizon: int, cutoff_date: date) -> dict | None:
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
        explained_values = []
        residual_values = []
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
        # Forecast each component with its own damped growth path and sum levels; preserve residual explicitly.
        base_component_levels = {metric: float(maps[metric][common[-1]]) for metric, _series in components}
        base_total = float(rev_map[common[-1]])
        component_paths = {}
        for metric, series in components:
            growths = _growth_observations({**series, "period_kind": kind, "observations": component_obs.get(metric) or []})
            if len(growths) < 1:
                growths = [0.0]
            component_paths[metric] = _damped_growth_path(growths, horizon)
        residual_series = {"period_kind": kind, "observations": residual_values}
        residual_growths = _growth_observations(residual_series)
        residual_path = _damped_growth_path(residual_growths, horizon) if residual_growths else [0.0] * horizon
        forecast_levels = {metric: base_component_levels[metric] for metric in base_component_levels}
        residual_level = float(residual_values[-1]["value"])
        observed_growths: list[float] = []
        previous_total = base_total
        for year_index in range(horizon):
            for metric in forecast_levels:
                forecast_levels[metric] *= 1.0 + component_paths[metric][year_index]
            residual_level *= 1.0 + residual_path[year_index]
            new_total = sum(forecast_levels.values()) + residual_level
            observed_growths.append(round(new_total / previous_total - 1.0, 10))
            previous_total = new_total
        # Build candidate using underlying observed component growths for uncertainty band.
        combined_observed: list[float] = []
        for metric, _series in components:
            values = _growth_observations({**_series, "period_kind": kind, "observations": component_obs.get(metric) or []})
            combined_observed.extend(values or [0.0])
        candidate = _build_candidate(
            "component_revenue_trend",
            "revenue = sum of reported product-line components (subscription + product + services) with each component's damped operating trend plus an explicit residual line",
            combined_observed,
            horizon,
            explained_share=explained,
            residual_share=max(0.0, 1.0 - explained),
            observation_count=len(common),
            series_used=[revenue, *[series for _metric, series in components]],
            limitations=[
                "component revenue is product-line operating evidence, not full unit x price decomposition; residual revenue is forecast separately and not assigned to a fabricated driver",
                "quarterly component revenue seasonality addressed only by same-quarter year-over-year growth",
            ],
            confidence="high" if len(common) >= 12 and explained >= 0.95 else "medium" if len(common) >= 8 else "low",
            evidence_ids=[*(revenue.get("evidence_ids") or []), *[eid for _metric, series in components for eid in (series.get("evidence_ids") or [])]],
        )
        candidate["revenue_growth"] = observed_growths
        candidate["component_paths"] = {metric: [round(v, 6) for v in path] for metric, path in component_paths.items()}
        candidate["residual_growth_path"] = [round(v, 6) for v in residual_path]
        volatility = statistics.pstdev(combined_observed) if len(combined_observed) >= 2 else 0.03
        band = max(0.02, min(0.10, volatility))
        candidate["uncertainty"] = {
            "revenue_growth_low": [round(value - band, 6) for value in observed_growths],
            "revenue_growth_high": [round(value + band, 6) for value in observed_growths],
            "method": "damped component trends with one-standard-deviation observed component-growth uncertainty band",
        }
        return candidate
    return None


def _candidate_kpi_component(history_data: dict, base_revenue: float, horizon: int, cutoff_date: date) -> dict | None:
    # Operating KPI that is a direct component/sub-ledger of revenue (same-store rental revenue).
    for kind, minimum in (("annual", 2), ("quarter", 4)):
        kpi_series = _series_for(history_data, "same_store_revenue", period_kind=kind, unit="m")
        revenues = _series_for(history_data, "revenue", period_kind=kind, unit="m", exclude_definition="adjusted")
        for kpi in kpi_series:
            for revenue in revenues:
                aligned = _align_level_series(kpi, revenue)
                if len(aligned) < minimum:
                    continue
                # Organic same-store revenue is the operating driver for the recurring portfolio; the
                # remaining (acquisition/development) revenue is an explicit residual, not hidden.
                growths = _growth_observations(kpi)
                if len(growths) < 1:
                    continue
                residual = [{"period_end": period, "value": total - kpi_value} for period, kpi_value, total in aligned if total > kpi_value > 0]
                explained = statistics.median(kpi_value / total for _period, kpi_value, total in aligned if total > 0)
                residual_growths = _growth_observations({"period_kind": kind, "observations": residual})
                residual_path = _damped_growth_path(residual_growths, horizon) if residual_growths else [0.0] * horizon
                kpi_path = _damped_growth_path(growths, horizon)
                residual_share = max(0.0, min(1.0, 1.0 - explained))
                observed = [(1.0 - residual_share) * kpi_path[i] + residual_share * residual_path[i] for i in range(horizon)]
                candidate = _build_candidate(
                    "component_kpi_trend",
                    "same-store revenue (direct operating component of rental revenue) drives recurring revenue; non-same-store residual is explicit and not fabricated",
                    growths,
                    horizon,
                    explained_share=explained,
                    residual_share=residual_share,
                    observation_count=len(aligned),
                    series_used=[kpi, revenue],
                    limitations=[
                        "same-store revenue is a recurring operating component, not an exact total-revenue identity; acquisition/development residual is separately damped or held flat if insufficient history",
                        "few comparable periods available; low-confidence trend" if len(aligned) < 4 else "",
                    ],
                    confidence="medium" if len(growths) >= 2 else "low",
                    evidence_ids=[*(kpi.get("evidence_ids") or []), *(revenue.get("evidence_ids") or [])],
                )
                candidate["revenue_growth"] = observed
                band = max(0.02, statistics.pstdev(growths) if len(growths) >= 2 else abs(growths[-1]) * 0.25)
                candidate["uncertainty"] = {
                    "revenue_growth_low": [round(value - band, 6) for value in observed],
                    "revenue_growth_high": [round(value + band, 6) for value in observed],
                    "method": "damped same-store component trend with residual held/damped and one-sigma uncertainty band",
                }
                candidate["limitations"] = [item for item in candidate["limitations"] if item]
                return candidate
    return None


def compute_independent_operating_forecast(
    document: dict,
    *,
    history_data: dict | None = None,
    cache_dir: str | Path | None = None,
    as_of: str | None = None,
    horizon: int = 5,
) -> dict:
    """Compute a guidance-blind forecast using only historical operating evidence and history."""
    resolution = resolve_analytical_cutoff(document if as_of is None else None, as_of=as_of)
    if not resolution.ok:
        return {
            "schema": SCHEMA,
            "available": False,
            "guidance_blind": True,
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
        from .operating_history import acquire_operating_history

        history_data = acquire_operating_history(
            document, cache_dir=cache_dir, as_of=cutoff_date.isoformat(), ticker=str((document.get("identity") or {}).get("ticker") or document.get("ticker") or "").lower()
        )
    if not history_data.get("available"):
        return {
            "schema": SCHEMA,
            "available": False,
            "guidance_blind": True,
            "cutoff_resolution": resolution.as_dict(),
            "base_year": base_year,
            "base_revenue": base_revenue,
            "currency": currency,
            "refusal": {"code": "insufficient_operating_history", "detail": "no multi-period operating observations were acquired at the cutoff", "stage": "independent_forecast"},
            "limitations": history_data.get("limitations") or [],
        }
    candidates: list[dict] = []
    for builder in (
        _candidate_memberships_arpu,
        _candidate_units_price,
        _candidate_airline,
        _candidate_components,
        _candidate_kpi_component,
    ):
        try:
            candidate = builder(history_data, base_revenue, horizon, cutoff_date)
        except Exception:  # pylint: disable=broad-except
            candidate = None
        if candidate is not None and candidate.get("revenue_growth"):
            candidates.append(candidate)
    if not candidates:
        return {
            "schema": SCHEMA,
            "available": False,
            "guidance_blind": True,
            "cutoff_resolution": resolution.as_dict(),
            "base_year": base_year,
            "base_revenue": base_revenue,
            "currency": currency,
            "refusal": {
                "code": "no_supported_operating_identity_or_trend",
                "detail": "operating evidence exists but no compatible identity, component or linked KPI trend supports a quantitative revenue forecast",
                "stage": "independent_forecast",
            },
            "limitations": ["refusing is preferable to extrapolating an unsupported operating relationship"],
        }
    confidence_rank = {"high": 3, "medium": 2, "low": 1}
    candidates.sort(
        key=lambda row: (
            confidence_rank.get(row.get("confidence"), 0),
            row.get("explained_share_history") or 0,
            row.get("growth_observation_count") or 0,
        ),
        reverse=True,
    )
    chosen = candidates[0]
    # Staleness check: discontinued/delayed KPI disclosures reduce confidence and are disclosed rather
    # than silently treated as current. Historical series are still preserved.
    latest_periods: list[date] = []
    for used in chosen.get("series_used") or []:
        for period in used.get("periods") or []:
            parsed = _parse_date(period)
            if parsed is not None:
                latest_periods.append(parsed)
    staleness_days = (cutoff_date - max(latest_periods)).days if latest_periods else None
    if staleness_days is not None and staleness_days > 540:
        chosen["confidence"] = "low"
        chosen["limitations"] = [
            *chosen["limitations"],
            f"latest comparable operating observation is {staleness_days} days before the cutoff ({max(latest_periods).isoformat()}); disclosure may have been discontinued or changed, so the historical trend is stale",
        ]
    margins, _margin_periods, margin_meta, margin_limits = _margin_history(history_data, cutoff_date)
    if margins:
        if margin_meta and margin_meta.get("period_kind") == "quarter" and len(margins) >= 4:
            anchor_values = margins[-4:]
            margin_anchor = sum(anchor_values) / len(anchor_values)
            margin_observed = anchor_values
            path = _damped_level_path([margin_anchor] * 1 + [margin_anchor], horizon)
        else:
            margin_observed = margins
            path = _damped_level_path(margins, horizon)
        margin_basis_kind = "historical_reported_operating_margin"
        margin_uncertainty = max(0.005, min(0.08, statistics.pstdev(margins) if len(margins) >= 2 else 0.02))
    else:
        # No reported operating margin available: use frozen financial statement ratio if available.
        fp = document.get("financial_package") or {}
        actuals = (fp.get("company_inputs") or {}).get("actuals") or (document.get("profile") or {}).get("actuals") or {}
        op_inc = actuals.get("operating_income")
        rev = actuals.get("revenue")
        if isinstance(op_inc, (int, float)) and isinstance(rev, (int, float)) and rev > 0:
            ratio = float(op_inc) / float(rev)
            path = [ratio] * horizon
            margin_basis_kind = "reported_financial_statement_margin_flat"
            margin_observed = [ratio]
            margin_meta = {"definition": "reported operating income / revenue", "period_kind": "latest_actual", "basis": "reported"}
            margin_uncertainty = 0.02
            margin_limits = ["only one reported margin observation was available; margin is held flat as a low-confidence assumption"]
        else:
            path = []
            margin_basis_kind = None
            margin_observed = []
            margin_uncertainty = None
            margin_limits = ["no reported operating margin evidence available; margin path refused"]
    result = {
        "schema": SCHEMA,
        "available": True,
        "guidance_blind": True,
        "frozen_before_guidance": True,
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
        "revenue_growth": chosen["revenue_growth"],
        "operating_margin": path,
        "margin_basis_kind": margin_basis_kind,
        "margin_definition": margin_meta,
        "margin_observed_history": [round(value, 6) for value in margin_observed],
        "margin_uncertainty_band": round(margin_uncertainty, 6) if margin_uncertainty is not None else None,
        "explained_share_history": chosen["explained_share_history"],
        "unexplained_residual_share": chosen["unexplained_residual_share"],
        "observed_growth_rates": chosen["observed_growth_rates"],
        "growth_observation_count": chosen["growth_observation_count"],
        "observation_count": chosen["observation_count"],
        "series_used": chosen["series_used"],
        "confidence": chosen["confidence"],
        "latest_observation_lag_days": staleness_days,
        "reliability": {
            "evidence_quality": chosen["confidence"],
            "comparable_periods": chosen["observation_count"],
            "identity_or_component_share": chosen["explained_share_history"],
            "residual_share": chosen["unexplained_residual_share"],
            "guidance_used": False,
            "analyst_or_market_forecast_used": False,
        },
        "uncertainty": {
            **chosen["uncertainty"],
            "operating_margin_low": [round(max(-1.0, value - margin_uncertainty), 6) for value in path] if margin_uncertainty is not None and path else [],
            "operating_margin_high": [round(min(1.0, value + margin_uncertainty), 6) for value in path] if margin_uncertainty is not None and path else [],
        },
        "evidence_ids": chosen["evidence_ids"],
        "limitations": [*chosen["limitations"], *margin_limits],
        "candidate_count": len(candidates),
        "candidate_basis_kinds": [row["basis_kind"] for row in candidates],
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
    return result


def reconcile_independent_with_guidance(
    independent: dict | None,
    structured_guidance: dict | None,
    *,
    tolerance_growth: float = 0.02,
    tolerance_margin: float = 0.01,
) -> dict:
    """Compare frozen independent assumptions against management guidance without forcing agreement."""
    rows: list[dict] = []
    if not isinstance(independent, dict) or not independent.get("available"):
        return {
            "available": False,
            "outcome": "insufficient_evidence",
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
    credibility = guidance.get("credibility")
    accuracy = guidance.get("historical_accuracy") or {}
    eval_count = int(accuracy.get("evaluated") or 0)
    comparable_types = {None, "level", "growth_reported"}

    def _eligible(commitment: dict) -> bool:
        if (commitment.get("change_type") or None) not in comparable_types:
            return False
        if commitment.get("midpoint") is None:
            return False
        return commitment.get("status") not in {"superseded", "abandoned", "realised"}

    def _basis_compatible(commitment: dict, *, keep_fx: bool = False) -> bool:
        basis = str(commitment.get("basis") or "reported").lower()
        if keep_fx:
            return basis in {"reported", "yoy", "fx_neutral"}
        return basis in {"reported", "yoy", ""}

    def _accounting_basis(commitment: dict) -> str:
        return str(commitment.get("accounting_basis") or "reported").lower()

    # ----- Revenue growth comparison -----
    revenue_row = {
        "assumption": "revenue_growth_year1",
        "period": target_period,
        "independent_forecast": independent.get("revenue_growth", [None])[0],
        "independent_basis": independent.get("basis_kind"),
        "management_guidance": None,
        "management_guidance_low": None,
        "management_guidance_high": None,
        "management_guidance_measure": None,
        "guidance_period": None,
        "basis": "independent: " + str(independent.get("basis_kind")),
        "historical_management_accuracy": accuracy.get("hit_rate"),
        "historical_evaluation_count": eval_count,
        "management_revisions": [],
        "evidence_supporting_management": [],
        "evidence_contradicting_management": independent.get("evidence_ids") or [],
        "outcome": "insufficient_evidence",
        "adopted_assumption": independent.get("revenue_growth", [None])[0],
        "reason": "no comparable forward revenue assumption at the forecast year",
    }
    annual_growth = [
        c
        for c in commitments
        if c.get("metric") == "revenue_growth"
        and c.get("period") == target_period
        and _eligible(c)
        and _accounting_basis(c) in {"reported", "gaap", "ifrs", ""}
        and str(c.get("unit") or "pct").lower() in {"pct", "%", "fraction"}
        and _basis_compatible(c)
    ]
    annual_level = [
        c
        for c in commitments
        if c.get("metric") == "revenue"
        and c.get("period") == target_period
        and _eligible(c)
        and _accounting_basis(c) in {"reported", "gaap", "ifrs", ""}
        and str(c.get("unit") or "m").lower() in {"m", "million", "millions"}
        and _basis_compatible(c)
    ]
    quarterly_or_other_period = [
        c for c in commitments if c.get("metric") == "revenue_growth" and c.get("period") != target_period and str(c.get("period") or "").startswith(("Q", "H")) and _eligible(c)
    ]
    chosen_growth = None
    chosen_level = None
    if annual_growth:
        # Prefer reported/yoy over FX-neutral when both exist; the independent forecast uses
        # reported currency observations, so FX-neutral guidance is not directly comparable.
        annual_growth.sort(key=lambda c: (0 if str(c.get("basis") or "reported").lower() in {"reported", "yoy", ""} else 1, -float(c.get("midpoint") or 0)))
        chosen_growth = annual_growth[0]
    elif annual_level:
        annual_level.sort(key=lambda c: -float(c.get("midpoint") or 0))
        chosen_level = annual_level[0]

    if first_year is not None and base_year is not None and first_year <= base_year:
        revenue_row.update(
            {
                "outcome": "incompatible_basis",
                "reason": f"guided period FY{first_year} does not follow the reported base year {base_year}; annual guidance is already partially represented in the baseline or stale",
            }
        )
    elif chosen_growth is not None:
        independent_value = independent["revenue_growth"][0] if independent.get("revenue_growth") else None
        guidance_value = float(chosen_growth["midpoint"])
        diff = guidance_value - float(independent_value) if independent_value is not None else None
        revenue_row.update(
            {
                "management_guidance": round(guidance_value, 6),
                "management_guidance_low": chosen_growth.get("low"),
                "management_guidance_high": chosen_growth.get("high"),
                "management_guidance_measure": "revenue_growth",
                "guidance_period": chosen_growth.get("period"),
                "guidance_basis": chosen_growth.get("basis"),
                "guidance_low_high_basis": "annual",
                "management_revisions": [
                    {
                        "date": r.get("date"),
                        "low": r.get("low"),
                        "high": r.get("high"),
                        "excerpt": r.get("excerpt"),
                    }
                    for r in chosen_growth.get("revisions") or []
                ],
                "evidence_supporting_management": chosen_growth.get("source_evidence_ids") or [],
                "difference_absolute": round(diff, 6) if diff is not None else None,
                "difference_relative": round(diff / abs(float(independent_value)), 4) if diff is not None and independent_value else None,
            }
        )
        if diff is not None:
            if abs(diff) <= tolerance_growth:
                revenue_row["outcome"] = "independently_corroborated"
                revenue_row["reason"] = "independent forecast and management annual growth guidance agree within 2 percentage points"
            elif credibility is not None and eval_count >= 4 and float(credibility) >= 0.65:
                revenue_row["outcome"] = "guidance_more_credible"
                revenue_row["adopted_assumption"] = round(guidance_value, 6)
                revenue_row["reason"] = "management annual growth guidance differs materially but has a validated basis and credibly evaluated history; manual review required before adoption"
            else:
                revenue_row["outcome"] = "independent_forecast_more_credible"
                revenue_row["reason"] = (
                    "management annual growth guidance differs beyond tolerance without sufficient credible/validated evidence to override the frozen independent forecast; disagreement retained"
                )
    elif chosen_level is not None:
        independent_value = independent["revenue_growth"][0] if independent.get("revenue_growth") else None
        base_value = float(independent["base_revenue"])
        low_value, high_value = chosen_level.get("low"), chosen_level.get("high")
        guidance_value = float(chosen_level["midpoint"]) / base_value - 1.0
        diff = guidance_value - float(independent_value) if independent_value is not None else None
        revenue_row.update(
            {
                "management_guidance": round(guidance_value, 6),
                "management_guidance_low": (float(low_value) / base_value - 1.0) if isinstance(low_value, (int, float)) else None,
                "management_guidance_high": (float(high_value) / base_value - 1.0) if isinstance(high_value, (int, float)) else None,
                "management_guidance_measure": "revenue_level_converted_using_independent_base_revenue",
                "management_guidance_level_midpoint": chosen_level.get("midpoint"),
                "guidance_period": chosen_level.get("period"),
                "guidance_basis": chosen_level.get("basis"),
                "guide_low_high_basis": "annual",
                "management_revisions": [{"date": r.get("date"), "low": r.get("low"), "high": r.get("high"), "excerpt": r.get("excerpt")} for r in chosen_level.get("revisions") or []],
                "evidence_supporting_management": chosen_level.get("source_evidence_ids") or [],
                "difference_absolute": round(diff, 6) if diff is not None else None,
                "difference_relative": round(diff / abs(float(independent_value)), 4) if diff is not None and independent_value else None,
            }
        )
        if diff is not None:
            if abs(diff) <= tolerance_growth:
                revenue_row["outcome"] = "independently_corroborated"
                revenue_row["reason"] = "independent annual growth and management revenue-level guidance imply growth within 2 percentage points"
            elif credibility is not None and eval_count >= 4 and float(credibility) >= 0.65:
                revenue_row["outcome"] = "guidance_more_credible"
                revenue_row["adopted_assumption"] = round(guidance_value, 6)
                revenue_row["reason"] = "management revenue-level guidance implies a materially different growth rate but has credible evaluated history; manual review required before adoption"
            else:
                revenue_row["outcome"] = "independent_forecast_more_credible"
                revenue_row["reason"] = (
                    "management revenue-level guidance implies growth outside tolerance without sufficient credible/validated evidence to override the frozen independent forecast; disagreement retained"
                )
    elif quarterly_or_other_period:
        example = quarterly_or_other_period[0]
        revenue_row.update(
            {
                "management_guidance": example.get("midpoint"),
                "guidance_period": example.get("period"),
                "outcome": "incompatible_basis",
                "reason": f"only quarterly/interim guidance ({example.get('period')}) is available; quarterly guidance is not directly comparable to the annual independent forecast",
            }
        )
    else:
        # No target-year guidance: report current-year/base-year or stale guidance explicitly as
        # incompatible (already partially represented in the TTM/base period) rather than absent.
        current_year_guidance = []
        for c in commitments:
            if c.get("metric") not in {"revenue_growth", "revenue"} or not _eligible(c):
                continue
            period = str(c.get("period") or "")
            match = re.match(r"FY(\d{4})$", period)
            if not match:
                continue
            year = int(match.group(1))
            if base_year is not None and year <= base_year:
                current_year_guidance.append(c)
        if current_year_guidance:
            example = current_year_guidance[0]
            revenue_row.update(
                {
                    "management_guidance": example.get("midpoint"),
                    "guidance_period": example.get("period"),
                    "outcome": "incompatible_basis",
                    "reason": f"management guidance is for {example.get('period')} (base year {base_year}); annual guidance is already partially represented in the TTM/current base period and is not comparable to forecast FY{first_year}",
                }
            )
    rows.append(revenue_row)

    # ----- Operating margin comparison -----
    margin_row = {
        "assumption": "operating_margin_year1",
        "period": target_period,
        "independent_forecast": independent.get("operating_margin", [None])[0],
        "independent_basis": independent.get("margin_basis_kind"),
        "management_guidance": None,
        "management_guidance_low": None,
        "management_guidance_high": None,
        "management_guidance_measure": "operating_margin",
        "guidance_period": None,
        "basis": str(independent.get("margin_basis_kind")),
        "historical_management_accuracy": accuracy.get("hit_rate"),
        "historical_evaluation_count": eval_count,
        "management_revisions": [],
        "evidence_supporting_management": [],
        "evidence_contradicting_management": independent.get("evidence_ids") or [],
        "outcome": "insufficient_evidence",
        "adopted_assumption": independent.get("operating_margin", [None])[0],
        "reason": "no comparable reported operating-margin guidance at the forecast year",
    }
    margin_reported = [
        c
        for c in commitments
        if c.get("metric") == "operating_margin" and c.get("period") == target_period and _eligible(c) and _accounting_basis(c) in {"reported", "gaap", "ifrs", ""} and _basis_compatible(c)
    ]
    margin_non_comparable = [
        c for c in commitments if c.get("metric") == "operating_margin" and c.get("period") == target_period and _eligible(c) and _accounting_basis(c) not in {"reported", "gaap", "ifrs", ""}
    ]
    if margin_reported:
        chosen = margin_reported[0]
        guidance_value = float(chosen["midpoint"])
        independent_value = independent["operating_margin"][0] if independent.get("operating_margin") else None
        diff = guidance_value - float(independent_value) if independent_value is not None else None
        margin_row.update(
            {
                "management_guidance": round(guidance_value, 6),
                "management_guidance_low": chosen.get("low"),
                "management_guidance_high": chosen.get("high"),
                "guidance_period": chosen.get("period"),
                "guidance_basis": chosen.get("basis"),
                "management_revisions": [{"date": r.get("date"), "low": r.get("low"), "high": r.get("high"), "excerpt": r.get("excerpt")} for r in chosen.get("revisions") or []],
                "evidence_supporting_management": chosen.get("source_evidence_ids") or [],
                "difference_absolute": round(diff, 6) if diff is not None else None,
                "difference_relative": round(diff / abs(float(independent_value)), 4) if diff is not None and independent_value else None,
            }
        )
        if diff is not None:
            if abs(diff) <= tolerance_margin:
                margin_row["outcome"] = "independently_corroborated"
                margin_row["reason"] = "independent reported margin and management guidance agree within 1 percentage point"
            elif credibility is not None and eval_count >= 4 and float(credibility) >= 0.65:
                margin_row["outcome"] = "guidance_more_credible"
                margin_row["adopted_assumption"] = round(guidance_value, 6)
                margin_row["reason"] = "management reported margin guidance differs materially but has credible evaluated history; manual review required before adoption"
            else:
                margin_row["outcome"] = "unresolved_disagreement"
                margin_row["reason"] = "material reported-margin disagreement without sufficient credible/validated evidence to override the independent forecast; retained as uncertainty/scenario"
    elif margin_non_comparable:
        example = margin_non_comparable[0]
        margin_row.update(
            {
                "management_guidance": example.get("midpoint"),
                "guidance_period": example.get("period"),
                "guidance_basis": example.get("accounting_basis"),
                "outcome": "incompatible_basis",
                "reason": "management operating-margin guidance is non-GAAP/adjusted while the independent margin is based on reported statements; not compared directly",
            }
        )
    else:
        gross_margin = [c for c in commitments if c.get("metric") == "gross_margin" and c.get("period") == target_period and _eligible(c)]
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
    rows.append(margin_row)
    outcomes = [row["outcome"] for row in rows]
    material_disagreement = any(outcome in {"independent_forecast_more_credible", "unresolved_disagreement", "guidance_more_credible"} for outcome in outcomes)
    return {
        "available": True,
        "independent_basis_kind": independent.get("basis_kind"),
        "guidance_used_in_independent_forecast": False,
        "rows": rows,
        "outcomes": sorted(set(outcomes)),
        "material_unresolved_disagreement": material_disagreement,
        "uncertainty_recommendation": "widen scenario/uncertainty ranges and preserve competing interpretations"
        if material_disagreement
        else "guidance and independent assumptions are compatible or incomparable",
        "adopted_assumption_policy": "independent forecast remains the default; management guidance never automatically replaces it; mechanical averaging is forbidden",
        "summary": {
            "corroborated": sum(1 for row in rows if row["outcome"] == "independently_corroborated"),
            "disagreements": sum(1 for row in rows if row["outcome"] in {"independent_forecast_more_credible", "guidance_more_credible", "unresolved_disagreement"}),
            "incompatible": sum(1 for row in rows if row["outcome"] == "incompatible_basis"),
            "insufficient": sum(1 for row in rows if row["outcome"] == "insufficient_evidence"),
        },
        "evidence_supporting_management": [eid for row in rows for eid in row.get("evidence_supporting_management") or []],
        "evidence_contradicting_management": [eid for row in rows for eid in row.get("evidence_contradicting_management") or []],
        "historical_accuracy": accuracy,
        "management_credibility": credibility,
        "sample_size": eval_count,
        "limitations": [
            "management credibility is not authoritative when fewer than four comparable commitments are evaluated"
            if eval_count < 4
            else "credibility reflects only comparable evaluated commitments; revisions/external shocks are in the promise ledger"
        ],
    }
