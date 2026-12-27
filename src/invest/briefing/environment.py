"""Macro, sector, geopolitical and commodity environment for the daily briefing.

This module reuses the production conditions report built by
:mod:`invest.conditions.production` (rich regional macro panels and/or the minimal
FRED-only macro) and the sector panels built by :mod:`invest.conditions.sectors`.
It never substitutes the Milestone-3 demonstration fixtures or neutral defaults:
missing series stay explicit ``unavailable`` with reasons, cached reports older
than the analytical cutoff are labelled stale, and indicator bands are
observable bands (``probability_basis="indicator_band_not_probability"``), never
calibrated recession/crash probabilities.

Offline is the default. Only an explicit ``refresh=True`` together with
``offline=False`` may call the existing live builder through a supplied HTTP
client; tests therefore never touch the network.
"""
# pylint: disable=too-many-lines

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..analysis.event_intelligence import assess_event_geopolitical_exposure, verify_event
from ..analysis.event_registry import classify_event_category, event_timeline, freshness_action, infer_lifecycle_status, point_in_time_event
from ..analysis.event_transmission import channels_for_event
from ..conditions.model import classify_operating_cycle
from ..conditions.production import build_production_conditions
from ..conditions.series import stress_band
from ..data.http import CachedHttpClient
from ..errors import ProviderError
from ..portfolio.classification import classify_instrument, sector_from_sic
from ..resources import data_json
from .contracts import CHANGE_STATUSES, DEFAULT_TIMEZONE, first_present, parse_datetime, round_or_none

try:  # pragma: no cover - data file ships with the repo
    _BANDS_DATA: dict[str, Any] = data_json("briefing/indicator_bands.json")
except Exception:  # pylint: disable=broad-exception-caught
    _BANDS_DATA = {"indicators": {}, "expected_core": {}, "bands": {}, "freshness": {}, "probability_basis": "indicator_band_not_probability"}

INDICATOR_DEFS: dict[str, dict[str, Any]] = dict(_BANDS_DATA.get("indicators") or {})
EXPECTED_CORE: dict[str, list[str]] = dict(_BANDS_DATA.get("expected_core") or {})
BAND_RULES: dict[str, Any] = dict(_BANDS_DATA.get("bands") or {})
FRESHNESS_TABLE: dict[str, Any] = dict(_BANDS_DATA.get("freshness") or {})
PROBABILITY_BASIS = "indicator_band_not_probability"

INDICATOR_BAND_POLICY = {
    "probability_basis": PROBABILITY_BASIS,
    "basis": "observable_indicator_bands_only",
    "note": (
        "Bands describe where an indicator sits versus its own history or a stated observable reference "
        "(yield-curve sign, Sahm 0.5 rule, NFCI zero, 2% inflation reference). They are never calibrated "
        "recession, crash or policy probabilities."
    ),
    "source_table": "data/briefing/indicator_bands.json",
}

_REGION_ALIASES = {"united_states": "us", "usa": "us", "euro_area": "europe", "eu": "europe", "europe_euro_area": "europe"}
_SKIP_KEYS = {
    "market_risk",
    "sources",
    "source_note",
    "coverage_note",
    "scenario_paths",
    "regional_availability",
    "hicp_selection",
    "hicp_fallback",
    "builder",
    "note",
    "as_of",
    "currency",
}
_CATEGORY_BY_PANEL = {
    "inflation": "inflation",
    "employment": "employment",
    "activity_and_demand": "growth",
    "activity": "growth",
    "yield_curve_and_real_rates": "yield_curve",
    "yield_curve": "yield_curve",
    "credit_and_lending": "credit_spreads",
    "credit": "credit_spreads",
    "financial_stress_and_liquidity": "financial_stress_liquidity",
    "financial_stress": "financial_stress_liquidity",
    "recession_indicators": "recession_indicators",
    "macro": "macro",
}
_GEO_CATEGORIES = {
    "tariff",
    "export_control",
    "trade_restriction",
    "sanctions",
    "armed_conflict_geopolitical_escalation",
    "supply_disruption",
    "trade_route_disruption",
    "commodity_supply_or_demand_change",
    "regulatory_change",
    "competition_ruling",
    "fiscal_policy",
    "industrial_subsidy",
    "government_procurement",
}
_GEO_KEYWORDS = (
    "tariff",
    "export control",
    "sanction",
    "antitrust",
    "competition ruling",
    "election",
    "tax reform",
    "shipping disruption",
    "armed conflict",
    "technology restriction",
    "trade restriction",
)
_COMMODITY_KEYS = {"brent_crude", "brent_oil", "wti_crude", "gold", "usd_per_eur", "eur_usd", "oil", "crude_oil"}


def _tz(name: str) -> ZoneInfo:
    """Return the requested zone, falling back to UTC for an unknown zone name."""
    try:
        return ZoneInfo(name or DEFAULT_TIMEZONE)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def _as_of(value: Any, timezone_name: str) -> datetime:
    """Parse the analytical cutoff (date-only means local midnight), defaulting to now UTC."""
    tz = _tz(timezone_name)
    parsed = parse_datetime(value, default_tz=tz) if value is not None else None
    return parsed or datetime.now(UTC)


def _num(value: Any) -> float | None:
    """Return a finite float for numeric input, else ``None``."""
    return round_or_none(value, 6)


def _truthy_status(status: Any) -> str:
    return str(status or "").strip().lower()


def _def_for(key: str, panel_category: str | None = None) -> dict[str, Any]:
    """Return the indicator definition for a leaf key, with a generic fallback."""
    known = INDICATOR_DEFS.get(key)
    if known:
        return dict(known)
    category = panel_category or "macro"
    if "sentiment" in key:
        category = "consumer_demand"
    elif "unemployment" in key or "payroll" in key or "claim" in key:
        category = "employment"
    elif "inflation" in key or "cpi" in key or "hicp" in key or "pce" in key:
        category = "inflation"
    elif "yield" in key or "slope" in key or "curve" in key or "real_yield" in key:
        category = "yield_curve" if "slope" in key or "curve" in key else "real_yields"
    elif "spread" in key or "oas" in key:
        category = "credit_spreads"
    elif "nfci" in key or "stress" in key or "liquidity" in key:
        category = "financial_stress_liquidity"
    elif "sahm" in key or "recession" in key or "cfnai" in key:
        category = "recession_indicators"
    elif "industrial" in key or "production" in key:
        category = "industrial_production"
    elif "retail" in key or "consumer" in key:
        category = "consumer_demand"
    elif "policy_rate" in key:
        category = "policy_rates"
    return {"label": key.replace("_", " ").title(), "category": category, "unit": None, "series_id": None, "frequency": "monthly", "good_direction": "neutral", "material_change": None}


def _band_for(key: str, category: str, value: float | None, percentile: float | None, good_direction: str) -> tuple[str, str]:  # pylint: disable=too-many-return-statements
    """Return an observable band and its basis; never a probability."""
    if value is None:
        return "unavailable", "no_observation"
    if percentile is not None:
        invert = good_direction == "up"
        band = stress_band(percentile, invert=invert)
        return f"{band}_vs_own_history", "historical_percentile_band_via_conditions_series_stress_band"
    rule_key = None
    if key in ("slope_10y_2y", "curve_10y_2y"):
        rule_key = "yield_curve_10y_2y"
    elif key == "sahm_realtime":
        rule_key = "sahm_realtime"
    elif key == "cfnai":
        rule_key = "cfnai"
    elif key in ("nfci", "financial_conditions"):
        rule_key = "nfci"
    elif key in ("hy_oas", "hy_credit_spread"):
        rule_key = "hy_spread"
    elif key == "vix_close":
        rule_key = "vix_close"
    elif key == "consumer_sentiment":
        rule_key = "consumer_sentiment"
    elif category == "inflation" and ("yoy" in key or key == "hicp"):
        rule_key = "inflation_yoy_percent"
    if rule_key is None:
        return "insufficient_sample_or_no_band_rule", "no_percentile_or_observable_rule_present; no band fabricated"
    for entry in BAND_RULES.get(rule_key) or []:
        if "max_exclusive" in entry and value < float(entry["max_exclusive"]):
            return str(entry["band"]), f"observable_value_band:{rule_key}"
        if "max_inclusive" in entry and value <= float(entry["max_inclusive"]):
            return str(entry["band"]), f"observable_value_band:{rule_key}"
        if "max_exclusive" not in entry and "max_inclusive" not in entry:
            return str(entry["band"]), f"observable_value_band:{rule_key}"
    return "insufficient_sample_or_no_band_rule", f"observable_value_band:{rule_key}_unmatched"


def _freshness_for(observation_date: str | None, as_of: datetime, frequency: str, cadence_days: float | None) -> tuple[str, int | None, bool]:
    """Compute frequency-aware freshness (fresh/stale/very_stale/unavailable) vs the cutoff."""
    if not observation_date:
        return "unavailable", None, True
    obs = parse_datetime(observation_date)
    if obs is None:
        return "unavailable", None, True
    age = (as_of.date() - obs.date()).days
    if age < 0:
        return "unavailable", age, True
    table = FRESHNESS_TABLE.get(frequency) or FRESHNESS_TABLE.get("unknown") or {"fresh_max_days": 45, "stale_max_days": 120}
    fresh_max = float(table.get("fresh_max_days", 45))
    stale_max = float(table.get("stale_max_days", 120))
    if cadence_days:
        fresh_max = max(fresh_max, min(2.0 * float(cadence_days) + 15.0, fresh_max))
        fresh_max = max(45.0, 2.0 * float(cadence_days) + 15.0) if frequency in ("daily", "weekly", "monthly") else fresh_max
        stale_max = max(120.0, 4.0 * float(cadence_days) + 30.0) if frequency in ("daily", "weekly", "monthly") else stale_max
    if age <= fresh_max:
        return "fresh", age, False
    if age <= stale_max:
        return "stale", age, True
    return "very_stale", age, True


def _leaf_fields(node: Any) -> dict[str, Any] | None:
    """Extract normalized fields from one indicator leaf, or ``None`` if not a leaf."""
    if isinstance(node, (int, float)) and not isinstance(node, bool):
        return {"value": float(node), "date": None, "previous_value": None, "previous_date": None, "change": None, "status": "available"}
    if not isinstance(node, dict):
        return None
    status = _truthy_status(node.get("status"))
    if status in ("missing", "unavailable", "insufficient_snapshot", "insufficient_evidence", "not_available"):
        return {
            "value": None,
            "date": None,
            "previous_value": None,
            "previous_date": None,
            "change": None,
            "status": "unavailable",
            "reason": str(node.get("reason") or node.get("note") or "series absent from supplied conditions"),
        }
    raw_value = first_present(node, "value", "current_value", "current", "level")
    if raw_value is None and isinstance(node.get("latest"), dict):
        raw_value = node["latest"].get("value")
    if raw_value is None and isinstance(node.get("latest"), (int, float)):
        raw_value = node["latest"]
    yoy_value = node.get("yoy") if isinstance(node.get("yoy"), (int, float)) else None
    date_value = first_present(node, "date", "observation_date", "latest_date", "period_end")
    if date_value is None and isinstance(node.get("latest"), dict):
        year = node["latest"].get("year")
        date_value = f"{year}-01-01" if year else None
    previous = first_present(node, "previous_value", "prior_value", "previous")
    change = node.get("change")
    if change is None:
        change = node.get("change_vs_prior_year")
    if raw_value is None and yoy_value is None:
        return None
    return {
        "value": raw_value,
        "yoy": yoy_value,
        "date": str(date_value)[:10] if date_value else None,
        "previous_value": previous,
        "previous_date": str(node.get("previous_date"))[:10] if node.get("previous_date") else None,
        "change": change,
        "status": "available",
        "percentile": node.get("percentile") if isinstance(node.get("percentile"), (int, float)) else None,
        "unit": node.get("unit") or node.get("units"),
        "series_id": node.get("series_id"),
        "source": node.get("source") if isinstance(node.get("source"), dict) else {},
        "stale_supplied": node.get("stale"),
    }


def _display_value(key: str, fields: dict[str, Any], defn: dict[str, Any]) -> tuple[float | None, float | None, str | None]:
    """Return (display_value, yoy_percent, unit) handling fraction-vs-percent YoY supplies."""
    raw = _num(fields.get("value"))
    yoy_raw = _num(fields.get("yoy"))
    yoy_percent = None
    if yoy_raw is not None:
        # Production minimal macro stores YoY as a fraction next to an index level;
        # rich panels store the YoY percent itself. Convert only the fraction form.
        yoy_percent = round(yoy_raw * 100.0, 6) if raw is not None and abs(raw) > 20 and abs(yoy_raw) <= 1.5 else yoy_raw
    is_yoy_key = "yoy" in key or key == "hicp"
    if is_yoy_key and yoy_percent is not None:
        # The YoY percent is the display basis for inflation/growth yoy keys when the
        # supplied value is an index level; otherwise the value already is the YoY.
        if raw is not None and abs(raw) > 20 and yoy_percent is not None and abs(yoy_raw or 0) <= 1.5:
            return yoy_percent, yoy_percent, "% yoy"
        if raw is not None and abs(raw) <= 20 and defn.get("unit") == "% yoy":
            return raw, raw, "% yoy"
    return raw, yoy_percent, str(fields.get("unit") or defn.get("unit") or "")


def _direction_and_material(defn: dict[str, Any], change: float | None, display: float | None, previous: float | None) -> tuple[str, bool, str]:
    """Return (direction, material_change, reason) for one indicator."""
    threshold = defn.get("material_change")
    threshold_f = float(threshold) if isinstance(threshold, (int, float)) else None
    effective_change = change
    if effective_change is None and display is not None and previous is not None:
        effective_change = round(display - previous, 6)
    if effective_change is None:
        return "unknown", False, "no_previous_observation_supplied; change unknown and not treated as zero"
    material = threshold_f is not None and abs(effective_change) >= threshold_f
    flat_tol = (threshold_f * 0.25) if threshold_f is not None else 1e-9
    if abs(effective_change) < flat_tol:
        return "flat", False, "change below materiality tolerance"
    direction = "rising" if effective_change > 0 else "falling"
    if material:
        return direction, True, f"absolute change {effective_change} meets material threshold {threshold_f}"
    return direction, False, "change present but below material threshold"


def _implications_for(category: str, direction: str, material: bool) -> list[str]:
    """Return conditional, non-forecast implications for one indicator direction."""
    if direction == "unknown":
        return ["No direction can be stated without a previous observation; monitor the next print rather than assuming stability."]
    templates = {
        "inflation": (
            "Disinflation pressure eases the inflation channel if sustained; policy expectations remain conditional on subsequent prints.",
            "Renewed inflation pressure would keep the inflation channel adverse if sustained.",
        ),
        "employment": ("Labor-market improvement supports consumer income; unemployment moves are lagging and revised.", "Labor-market deterioration would pressure household income if sustained."),
        "growth": ("Stronger activity supports demand-sensitive revenues; confirm with independent activity indicators.", "Weaker activity pressures demand-sensitive revenues if sustained."),
        "consumer_demand": ("Consumer demand indicators support spending-sensitive revenues if sustained.", "Weak consumer indicators pressure spending-sensitive revenues if sustained."),
        "industrial_production": ("Industrial activity improvement supports cyclical volumes if sustained.", "Industrial contraction pressures cyclical volumes if sustained."),
        "credit_spreads": ("Spread tightening eases credit conditions for marginal borrowers.", "Spread widening tightens credit conditions if sustained."),
        "financial_stress_liquidity": (
            "Easing financial conditions support liquidity for borrowers and markets.",
            "Tightening financial conditions (higher NFCI/stress) constrain liquidity if sustained.",
        ),
        "yield_curve": (
            "A steepening/less inverted curve removes one late-cycle signal; it is not a growth forecast.",
            "A flattening/inverting curve adds a late-cycle caution signal; it is not a calibrated recession probability.",
        ),
        "recession_indicators": (
            "Recession-indicator levels remain below their observable trigger/reference.",
            "An observable recession-indicator trigger/reference breach is present; this is a band, not a probability.",
        ),
        "volatility": ("Lower volatility reduces near-term stress premia if sustained.", "Higher volatility raises stress/liquidity premia if sustained."),
    }
    falling, rising = templates.get(
        category,
        ("Direction noted from the supplied observation; implications require corroborating evidence.", "Direction noted from the supplied observation; implications require corroborating evidence."),
    )
    text = rising if direction == "rising" else falling
    prefix = "Material move: " if material else ""
    return [prefix + text]


def _normalize_leaf(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    *,
    region: str,
    key: str,
    node: Any,
    panel_category: str | None,
    as_of: datetime,
    supplied_freshness: dict[str, Any],
    cadences: dict[str, Any],
    stale_series: set[str],
) -> dict[str, Any] | None:
    """Normalize one raw leaf into the stable briefing indicator shape."""
    fields = _leaf_fields(node)
    if fields is None:
        return None
    defn = _def_for(key, panel_category)
    series_id = fields.get("series_id") or defn.get("series_id")
    display, yoy_percent, unit = _display_value(key, fields, defn)
    previous_raw = _num(fields.get("previous_value"))
    # Previous values supplied beside a YoY-percent display share that basis in rich
    # panels; beside an index level (minimal macro) no prior YoY is available and
    # previous stays None rather than being guessed.
    index_level_mismatch = previous_raw is not None and display is not None and abs(display) <= 20 < abs(previous_raw)
    previous = None if index_level_mismatch else previous_raw
    change_raw = _num(fields.get("change"))
    if change_raw is not None and previous is not None and display is not None:
        change_raw = round(display - previous, 6) if abs(change_raw - (display - previous)) < 1e-6 else change_raw
    change = change_raw if change_raw is not None else (round(display - previous, 6) if display is not None and previous is not None else None)
    direction, material, material_reason = _direction_and_material(defn, change, display, previous)
    obs_date = fields.get("date")
    obs_dt = parse_datetime(obs_date, default_tz=as_of.tzinfo) if obs_date else None
    future_observation = bool(obs_dt and obs_dt > as_of)
    if future_observation:
        fields = {**fields, "status": "unavailable", "reason": "observation date after analytical cutoff; refused rather than substituting future evidence"}
        display = None
        previous = None
        change = None
        material = False
        direction = "unknown"
        obs_date = None
    frequency = str(defn.get("frequency") or "monthly")
    cadence = cadences.get(series_id) if series_id else None
    freshness_label, age_days, is_stale = _freshness_for(obs_date, as_of, frequency, float(cadence) if isinstance(cadence, (int, float)) else None)
    if future_observation:
        freshness_label, is_stale = "unavailable", True
    supplied_label = supplied_freshness.get(series_id) if series_id else None
    if series_id and series_id in stale_series:
        is_stale = True
        if freshness_label == "fresh":
            freshness_label = "stale"
    status = "available" if display is not None and freshness_label != "unavailable" else "unavailable"
    if fields.get("status") == "unavailable":
        status = "unavailable"
    band, band_basis = _band_for(key, str(defn.get("category") or "macro"), display if status == "available" else None, fields.get("percentile"), str(defn.get("good_direction") or "neutral"))
    source = dict(fields.get("source") or {})
    if not source and series_id:
        source = {"provider": "FRED", "series_id": series_id}
    vintage = first_present(source, "retrieved_at", "vintage_end", "last_updated") or (fields.get("source") or {}).get("retrieved_at") if isinstance(fields.get("source"), dict) else None
    missing: list[str] = []
    if status != "available":
        missing.append(fields.get("reason") or "no observation supplied in the conditions report")
    indicator_id = f"{region}.{key}"
    return {
        "indicator_id": indicator_id,
        "region": region,
        "key": key,
        "label": str(defn.get("label") or key),
        "category": str(defn.get("category") or panel_category or "macro"),
        "status": status,
        "value": display if status == "available" else None,
        "raw_value": fields.get("value") if status == "available" else None,
        "yoy_percent": yoy_percent if status == "available" else None,
        "unit": unit or None,
        "date": obs_date if status == "available" else None,
        "observation_date": obs_date if status == "available" else None,
        "previous_value": previous if status == "available" else None,
        "previous_date": fields.get("previous_date") if status == "available" else None,
        "change": change if status == "available" else None,
        "direction": direction if status == "available" else "unknown",
        "material_change": bool(material and status == "available"),
        "material_change_reason": material_reason if status == "available" else "unavailable; not neutral",
        "freshness": freshness_label,
        "freshness_supplied": supplied_label,
        "age_days": age_days,
        "stale": bool(is_stale and status == "available"),
        "band": band,
        "band_basis": band_basis,
        "probability_basis": PROBABILITY_BASIS if str(defn.get("category")) in ("recession_indicators", "volatility") or key in ("slope_10y_2y", "curve_10y_2y", "sahm_realtime") else None,
        "series_id": series_id,
        "frequency": frequency,
        "source": source,
        "vintage": str(vintage) if vintage else None,
        "implications": _implications_for(str(defn.get("category") or "macro"), direction, bool(material))
        if status == "available"
        else ["Unavailable evidence must not be treated as neutral or zero."],
        "missing_evidence": missing,
        "good_direction": str(defn.get("good_direction") or "neutral"),
    }


def _collect_region_indicators(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    region: str,
    node: Any,
    *,
    as_of: datetime,
    supplied_freshness: dict[str, Any],
    cadences: dict[str, Any],
    stale_series: set[str],
) -> list[dict[str, Any]]:
    """Collect and normalize all macro indicator leaves under one region node."""
    found: list[dict[str, Any]] = []
    seen: set[str] = set()

    def walk(current: Any, key: str, panel_category: str | None, depth: int) -> None:
        if depth > 6:
            return
        if key in _SKIP_KEYS:
            return
        fields = _leaf_fields(current)
        is_scalar_leaf = isinstance(current, (int, float)) and not isinstance(current, bool) and key in INDICATOR_DEFS
        # Container panels (dicts of sub-panels) also pass _leaf_fields when they
        # carry a status; only treat dicts with leaf-like content as leaves.
        leaf_like = is_scalar_leaf or (
            isinstance(current, dict)
            and (
                any(k in current for k in ("value", "latest", "yoy", "current_value"))
                or _truthy_status(current.get("status")) in ("missing", "unavailable", "insufficient_snapshot", "insufficient_evidence")
            )
        )
        if fields is not None and leaf_like:
            ind = _normalize_leaf(region=region, key=key, node=current, panel_category=panel_category, as_of=as_of, supplied_freshness=supplied_freshness, cadences=cadences, stale_series=stale_series)
            if ind and ind["indicator_id"] not in seen:
                seen.add(ind["indicator_id"])
                found.append(ind)
            return
        if isinstance(current, dict):
            child_panel = _CATEGORY_BY_PANEL.get(key, panel_category)
            for child_key, child_value in sorted(current.items(), key=lambda item: str(item[0])):
                if child_key in ("market_risk", "sources"):
                    continue
                walk(child_value, str(child_key), child_panel, depth + 1)
        elif isinstance(current, list):
            for item in current:
                if isinstance(item, dict):
                    walk(item, key, panel_category, depth + 1)

    if isinstance(node, dict):
        macro_node = node.get("macro") if isinstance(node.get("macro"), dict) else None
        root = macro_node if macro_node is not None else node
        if macro_node is not None:
            for key, value in sorted(root.items(), key=lambda item: str(item[0])):
                walk(value, str(key), "macro", 0)
        else:
            for key, value in sorted(root.items(), key=lambda item: str(item[0])):
                if key in ("market_risk", "sources", "region", "currency"):
                    continue
                walk(value, str(key), _CATEGORY_BY_PANEL.get(str(key)), 0)
    found.sort(key=lambda row: row["indicator_id"])
    return found


def _expected_unavailable(region: str, present_keys: set[str]) -> list[dict[str, Any]]:
    """Create explicit unavailable indicators for expected core series that are absent."""
    rows = []
    for key in EXPECTED_CORE.get(region) or []:
        if key in present_keys:
            continue
        defn = _def_for(key)
        rows.append(
            {
                "indicator_id": f"{region}.{key}",
                "region": region,
                "key": key,
                "label": str(defn.get("label") or key),
                "category": str(defn.get("category") or "macro"),
                "status": "unavailable",
                "value": None,
                "raw_value": None,
                "yoy_percent": None,
                "unit": defn.get("unit"),
                "date": None,
                "observation_date": None,
                "previous_value": None,
                "previous_date": None,
                "change": None,
                "direction": "unknown",
                "material_change": False,
                "material_change_reason": "expected core series absent from supplied conditions; unavailable is not neutral",
                "freshness": "unavailable",
                "freshness_supplied": None,
                "age_days": None,
                "stale": False,
                "band": "unavailable",
                "band_basis": "series_absent",
                "probability_basis": PROBABILITY_BASIS if key in ("slope_10y_2y", "curve_10y_2y", "sahm_realtime") else None,
                "series_id": defn.get("series_id"),
                "frequency": str(defn.get("frequency") or "monthly"),
                "source": {},
                "vintage": None,
                "implications": ["Unavailable evidence must not be treated as neutral or zero."],
                "missing_evidence": ["expected core series absent from supplied/cached conditions report"],
                "good_direction": str(defn.get("good_direction") or "neutral"),
            }
        )
    return rows


def _market_risk_summary(node: Any) -> dict[str, Any]:
    """Normalize a regional market-risk panel to compact, dated fields."""
    if not isinstance(node, dict):
        return {"status": "unavailable", "reason": "no market-risk panel supplied for this region"}
    proxies = node.get("proxies") if isinstance(node.get("proxies"), dict) else {}
    proxy_rows = []
    for symbol, proxy in sorted(proxies.items()):
        if not isinstance(proxy, dict):
            continue
        proxy_rows.append(
            {
                "symbol": symbol,
                "status": proxy.get("status"),
                "observation_date": proxy.get("observation_date"),
                "returns_usd_proxy": proxy.get("returns_usd_proxy") or {},
                "returns_eur": proxy.get("returns_eur") or {},
                "drawdown_from_peak": _num(proxy.get("drawdown_from_peak")),
                "realized_volatility_20d_pct": _num(proxy.get("realized_volatility_20d_pct")),
                "latest_fx_usd_per_eur": _num(proxy.get("latest_fx_usd_per_eur")),
            }
        )
    return {
        "status": "available" if proxy_rows else "unavailable",
        "observation_date": proxy_rows[0]["observation_date"] if proxy_rows else None,
        "proxies": proxy_rows,
        "basket_equal_weight_6m_usd_proxy_return": _num(node.get("basket_equal_weight_6m_usd_proxy_return")),
        "basket_average_20d_realized_vol_pct": _num(node.get("basket_average_20d_realized_vol_pct")),
        "basket_average_drawdown": _num(node.get("basket_average_drawdown")),
        "valid_proxy_count": node.get("valid_proxy_count"),
        "proxy_count": node.get("proxy_count"),
        "sample_quality": node.get("sample_quality") if isinstance(node.get("sample_quality"), dict) else {},
        "sources": node.get("sources") if isinstance(node.get("sources"), dict) else {},
        "note": "USD-listed ETF proxies; instrument currency is not geographic economic exposure and price returns are not operating fundamentals.",
    }


def _volatility_indicators(report: dict[str, Any], market_data: Any, as_of: datetime) -> list[dict[str, Any]]:
    """Extract VIX/VX volatility indicators when present in report or market data."""
    candidates: list[Any] = []
    for container in (report, market_data if isinstance(market_data, dict) else {}):
        if not isinstance(container, dict):
            continue
        for key in ("volatility", "volatility_conditions", "vix", "market_volatility"):
            if isinstance(container.get(key), dict):
                candidates.append(container[key])
    rows: list[dict[str, Any]] = []
    for panel in candidates:
        status = _truthy_status(panel.get("status"))
        vix_value = _num(first_present(panel, "vix_close", "vix", "value"))
        if vix_value is None and isinstance(panel.get("value"), (int, float)):
            vix_value = _num(panel["value"])
        if status == "missing" or vix_value is None:
            rows.append(
                {
                    "indicator_id": "global.volatility",
                    "region": "global",
                    "key": "volatility",
                    "label": "Volatility (VIX panel)",
                    "category": "volatility",
                    "status": "unavailable",
                    "value": None,
                    "date": panel.get("observation_date"),
                    "observation_date": panel.get("observation_date"),
                    "previous_value": None,
                    "previous_date": None,
                    "change": None,
                    "direction": "unknown",
                    "material_change": False,
                    "material_change_reason": panel.get("reason") or "volatility panel unavailable",
                    "freshness": "unavailable",
                    "age_days": None,
                    "stale": False,
                    "band": panel.get("stress_band") or "unavailable",
                    "band_basis": "supplied_volatility_panel",
                    "probability_basis": PROBABILITY_BASIS,
                    "series_id": None,
                    "source": panel.get("sources") if isinstance(panel.get("sources"), dict) else {},
                    "implications": ["Unavailable volatility evidence must not be treated as calm/neutral."],
                    "missing_evidence": [panel.get("reason") or "VIX/VX panel not supplied"],
                }
            )
            continue
        percentile = panel.get("vix_percentile_3y") if isinstance(panel.get("vix_percentile_3y"), (int, float)) else None
        band, band_basis = _band_for("vix_close", "volatility", vix_value, percentile, "down")
        if panel.get("stress_band"):
            band = str(panel["stress_band"])
            band_basis = "supplied_volatility_panel_stress_band (observable band, not a probability)"
        obs_date = str(panel.get("observation_date") or panel.get("date") or "")[:10] or None
        freshness_label, age_days, is_stale = _freshness_for(obs_date, as_of, "daily", None)
        vx = panel.get("vix_futures") if isinstance(panel.get("vix_futures"), dict) else {}
        term_note = vx.get("term_structure") or vx.get("front_month") or vx.get("status") or "VX term structure not supplied"
        rows.append(
            {
                "indicator_id": "global.vix_close",
                "region": "global",
                "key": "vix_close",
                "label": "VIX close",
                "category": "volatility",
                "status": "available" if freshness_label != "unavailable" else "unavailable",
                "value": vix_value,
                "unit": "index points",
                "date": obs_date,
                "observation_date": obs_date,
                "previous_value": None,
                "previous_date": None,
                "change": _num(panel.get("vix_1d_change")),
                "direction": "rising" if _num(panel.get("vix_1d_change")) and float(panel.get("vix_1d_change")) > 0 else ("falling" if _num(panel.get("vix_1d_change")) else "unknown"),
                "material_change": bool(_num(panel.get("vix_1d_change")) is not None and abs(float(panel.get("vix_1d_change"))) >= 3),
                "material_change_reason": "VIX 1-day change versus 3-point material tolerance",
                "freshness": freshness_label,
                "age_days": age_days,
                "stale": bool(is_stale),
                "band": band,
                "band_basis": band_basis,
                "probability_basis": PROBABILITY_BASIS,
                "series_id": "VIXCLS",
                "percentile_3y": percentile,
                "vx_term_structure": term_note,
                "source": panel.get("sources") if isinstance(panel.get("sources"), dict) else {},
                "implications": _implications_for("volatility", "rising" if band in ("high", "elevated", "high_stress") else "falling", False),
                "missing_evidence": list(panel.get("missing_components") or []),
            }
        )
    return rows


def _sector_alias_key(name: str) -> str:
    """Normalize a sector name/id for matching against position sectors."""
    text = str(name or "").strip().lower().replace("&", "and").replace("-", " ").replace("_", " ")
    text = " ".join(text.split())
    aliases = {
        "tech": "technology",
        "healthcare": "health care",
        "health": "health care",
        "consumer disc": "consumer discretionary",
        "consumer stap": "consumer staples",
        "comm services": "communication services",
        "fin": "financials",
        "indust": "industrials",
        "mat": "materials",
        "util": "utilities",
        "realest": "real estate",
    }
    return aliases.get(text.replace(" ", ""), aliases.get(text, text))


def _position_sector(position: dict[str, Any]) -> tuple[str | None, str, str]:
    """Return (sector, evidence_source, confidence) for one portfolio position."""
    explicit = first_present(position, "sector", "economic_sector", "gics_sector")
    classification = position.get("classification") if isinstance(position.get("classification"), dict) else {}
    if not explicit:
        explicit = classification.get("sector")
    if explicit and str(explicit).lower() not in ("unknown", "unclassified", ""):
        return str(explicit), "position_sector_field", "high"
    ticker = str(first_present(position, "ticker", "symbol") or "").split(".", maxsplit=1)[0]
    result = classify_instrument({"symbol": ticker, "name": str(position.get("name") or position.get("issuer_name") or "")})
    if result.sector and result.sector != "Unknown":
        confidence = "medium" if result.source in ("curated_instrument_table", "curated_sector_lookup") else "low"
        return str(result.sector), str(result.source), confidence
    # SIC fallback when a position carries a SIC code.
    sic = str(position.get("sic") or "")
    if sic:
        sector, _industry, confidence = sector_from_sic(sic, str(position.get("industry") or ""))
        if sector != "Unknown":
            return sector, "sic_mapping", confidence
    return None, "unclassified", "low"


def _position_identity(position: dict[str, Any]) -> dict[str, Any]:
    """Return the stable identity/weight fields for one position."""
    ticker = first_present(position, "ticker", "symbol", "listing_id")
    issuer_id = first_present(position, "issuer_id", "company_id", "canonical_issuer_key") or ticker
    weight = _num(first_present(position, "nav_weight", "weight", "weight_fraction"))
    if weight is None:
        pct = _num(first_present(position, "nav_weight_pct", "weight_pct", "weight_percent"))
        weight = round(pct / 100.0, 6) if pct is not None else None
    return {
        "issuer_id": str(issuer_id) if issuer_id else None,
        "ticker": str(ticker) if ticker else None,
        "name": first_present(position, "name", "issuer_name"),
        "weight": weight,
        "sector": _position_sector(position)[0],
    }


def _sector_holdings(sector_names: set[str], positions: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Map portfolio positions to one sector entry with evidence and confidence."""
    rows = []
    for position in positions or []:
        if not isinstance(position, dict):
            continue
        sector, source, confidence = _position_sector(position)
        if not sector or _sector_alias_key(sector) not in sector_names:
            continue
        identity = _position_identity(position)
        rows.append(
            {
                "issuer_id": identity["issuer_id"],
                "ticker": identity["ticker"],
                "name": identity["name"],
                "sector": sector,
                "weight": identity["weight"],
                "evidence": f"sector_mapping:{source}",
                "confidence": confidence,
                "reason": f"Holding sector '{sector}' matches this sector cycle via {source}; operating-cycle applicability to the single company is not verified by the sector proxy alone.",
            }
        )
    rows.sort(key=lambda row: (str(row.get("issuer_id") or ""), str(row.get("ticker") or "")))
    return rows


def _operating_indicators_view(entry: dict[str, Any], as_of: datetime) -> dict[str, Any]:
    """Normalize the operating-cycle view of one sector entry, strictly separate from price."""
    operating = entry.get("operating_cycle_view") if isinstance(entry.get("operating_cycle_view"), dict) else {}
    indicators_raw = operating.get("indicators") if isinstance(operating.get("indicators"), list) else []
    indicators = []
    for raw in indicators_raw:
        if not isinstance(raw, dict):
            continue
        obs_date = str(raw.get("date") or raw.get("observation_date") or "")[:10] or None
        freshness_label, age_days, is_stale = _freshness_for(obs_date, as_of, "monthly", None)
        if isinstance(raw.get("freshness"), dict) and raw["freshness"].get("stale") is True:
            freshness_label = "stale" if freshness_label == "fresh" else freshness_label
            is_stale = True
        indicators.append(
            {
                "series_id": raw.get("series_id"),
                "label": raw.get("label"),
                "status": raw.get("status") or ("available" if raw.get("latest") is not None or raw.get("value") is not None else "unavailable"),
                "value": _num(first_present(raw, "latest", "value")),
                "date": obs_date,
                "direction": raw.get("direction") or "unknown",
                "momentum_change": _num(raw.get("momentum_change")),
                "freshness": freshness_label,
                "age_days": age_days,
                "stale": bool(is_stale),
                "source": raw.get("source") if isinstance(raw.get("source"), dict) else {},
                "unit": raw.get("unit"),
            }
        )
    valid = [row for row in indicators if row["status"] == "available" and row["value"] is not None]
    improving = operating.get("improving_count")
    deteriorating = operating.get("deteriorating_count")
    if not isinstance(improving, int):
        improving = sum(1 for row in valid if row["direction"] == "improving")
    if not isinstance(deteriorating, int):
        deteriorating = sum(1 for row in valid if row["direction"] == "deteriorating")
    level_score = _num(operating.get("level_score"))
    momentum_score = _num(operating.get("momentum_score"))
    classification = str(operating.get("classification") or entry.get("classification") or "")
    if classification not in ("expansion", "contraction", "stabilization", "recovery", "mixed", "insufficient_evidence") and (level_score is not None or valid):
        classification = classify_operating_cycle(
            level_score=level_score,
            momentum_score=momentum_score,
            improving_count=int(improving),
            deteriorating_count=int(deteriorating),
            valid_count=len(valid),
        )
    if not classification:
        classification = "insufficient_evidence"
    return {
        "classification": classification,
        "indicators": indicators,
        "indicator_count": len(valid),
        "improving_count": int(improving),
        "deteriorating_count": int(deteriorating),
        "level_score": level_score,
        "momentum_score": momentum_score,
        "basis": "operating indicators only (FRED/operating series); market prices excluded from this classification",
    }


def _price_label(entry: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Return a market-price-only label and normalized price view for one sector."""
    price = entry.get("market_price_view") if isinstance(entry.get("market_price_view"), dict) else {}
    relative = price.get("relative_returns_vs_spy") if isinstance(price.get("relative_returns_vs_spy"), dict) else {}
    if not relative and isinstance(entry.get("relative_returns_vs_spy"), dict):
        relative = entry["relative_returns_vs_spy"]
    rel6 = _num(relative.get("6m")) if isinstance(relative, dict) else None
    drawdown = _num(first_present(price, "drawdown_from_1y_peak") or entry.get("drawdown_from_1y_peak"))
    view = {
        "observation_date": price.get("observation_date") or entry.get("observation_date"),
        "returns_usd_proxy": price.get("returns_usd_proxy") or entry.get("returns") or {},
        "returns_eur": price.get("returns_eur") or {},
        "relative_returns_vs_spy": relative if isinstance(relative, dict) else {},
        "relative_6m": rel6,
        "drawdown_from_1y_peak": drawdown,
        "above_200d_average": price.get("above_200d_average", entry.get("above_200d_average")),
        "realized_volatility_20d_pct": _num(first_present(price, "realized_volatility_20d_pct") or entry.get("realized_volatility_20d_pct")),
        "basis": "market-price performance only; not operating fundamentals and not valuation",
    }
    if rel6 is None and drawdown is None:
        return "insufficient_price_evidence", view
    if rel6 is not None and rel6 > 0.05:
        return "strong_relative_price", view
    if (rel6 is not None and rel6 < -0.05) or (drawdown is not None and drawdown < -0.20):
        return "weak_relative_price", view
    return "neutral_or_mixed_price", view


def _sector_cycle(entry: dict[str, Any], positions: list[dict[str, Any]] | None, as_of: datetime) -> dict[str, Any]:
    """Classify one sector operating cycle while keeping price/valuation separate."""
    sector_id = str(entry.get("sector_id") or _sector_alias_key(str(entry.get("sector") or "sector")).replace(" ", "_"))
    sector_name = str(entry.get("sector") or sector_id)
    operating = _operating_indicators_view(entry, as_of)
    price_label, price_view = _price_label(entry)
    valuation = (
        entry.get("valuation_view")
        if isinstance(entry.get("valuation_view"), dict)
        else {"status": "insufficient_evidence", "note": "No sector valuation view supplied; price performance is not a valuation measure."}
    )
    op_class = operating["classification"]
    improving = int(operating["improving_count"])
    deteriorating = int(operating["deteriorating_count"])
    momentum = operating["momentum_score"]
    labels: list[str] = []
    reasons: list[str] = []
    if op_class == "expansion":
        primary = "expanding"
    elif op_class == "recovery":
        primary = "potential_early_recovery"
    elif op_class == "contraction":
        primary = "contracting"
    elif op_class == "stabilization":
        primary = "slowing" if (momentum is not None and momentum <= 0.45 and deteriorating >= improving) else "stabilizing"
    elif op_class == "mixed":
        primary = "slowing" if deteriorating > improving else "stabilizing"
        reasons.append("Operating indicators are mixed; the primary label reflects the majority direction and remains low-confidence.")
    else:
        primary = "insufficient_evidence"
    labels.append(primary)
    # Valuation labels are gated on actual valuation evidence, never on price alone.
    valuation_percentile = _num(first_present(valuation, "percentile", "valuation_percentile", "pe_percentile"))
    if valuation_percentile is not None and valuation_percentile >= 0.9:
        labels.append("overheated_valuations_possible")
        reasons.append("Sector valuation percentile is at/above the 0.9 observable band supplied in valuation evidence.")
    elif valuation_percentile is not None and valuation_percentile <= 0.1:
        labels.append("potentially_excessively_punished_valuation_evidence")
    if price_label == "weak_relative_price" and op_class in ("expansion", "recovery", "stabilization") and deteriorating < 2:
        labels.append("potentially_excessively_punished_conditional")
        reasons.append(
            "Price is weak while operating indicators are not contracting; this is conditional only — a declining price alone is not a "
            "cyclical opportunity and cheapness is unverified without valuation evidence."
        )
    if price_label == "weak_relative_price" and op_class in ("contraction", "insufficient_evidence"):
        reasons.append(
            "A declining sector price is NOT labeled a cyclical opportunity: operating evidence is contracting or insufficient, so price weakness alone proves neither recovery nor cheapness."
        )
    if price_label == "strong_relative_price" and op_class in ("contraction", "mixed") and deteriorating > improving:
        reasons.append("A rising sector price is NOT labeled improving fundamentals: operating indicators are weakening/mixed, so price strength alone proves neither expansion nor overvaluation.")
    if price_label == "strong_relative_price" and op_class == "insufficient_evidence":
        reasons.append("Price strength with insufficient operating evidence is not an operating expansion signal.")
    if not reasons:
        reasons.append("Operating classification uses operating indicators only; the market-price view is reported separately and does not change the operating label.")
    holdings = _sector_holdings({_sector_alias_key(sector_name), _sector_alias_key(sector_id)}, positions)
    confidence = "low"
    if operating["indicator_count"] >= 2 and improving + deteriorating >= 1 and not any(row["stale"] for row in operating["indicators"] if row["status"] == "available"):
        confidence = "medium"
    missing: list[str] = []
    if operating["indicator_count"] < 2:
        missing.append("fewer than two independent operating indicators available")
    if not valuation or valuation.get("status") == "insufficient_evidence":
        missing.append("sector fundamental valuation history not supplied; overheated/punished-valuation labels are therefore gated")
    return {
        "sector_id": sector_id,
        "sector": sector_name,
        "proxy_etf": entry.get("proxy_etf"),
        "classification": primary,
        "labels": labels,
        "operating_cycle": operating,
        "operating_fundamentals": operating,
        "operating_label": primary,
        "market_price_view": price_view,
        "market_price_performance": price_view,
        "market_price_label": price_label,
        "valuation_view": valuation,
        "separation_reasons": reasons,
        "affected_holdings": holdings,
        "confidence": confidence,
        "missing_evidence": missing,
        "market_lead_supplied": entry.get("market_lead"),
    }


def _company_context(position: dict[str, Any]) -> dict[str, Any]:
    """Build the minimal company context consumed by geopolitical exposure assessment."""
    identity = _position_identity(position)
    geography = [str(v) for v in (position.get("geography_sales") or position.get("geography_production") or []) if v]
    country = position.get("country") or position.get("geography") or position.get("domicile")
    if country and str(country) not in geography:
        geography.append(str(country))
    products = [str(v) for v in (position.get("products") or position.get("segments") or []) if v]
    industry = position.get("industry")
    if industry and str(industry) not in products:
        products.append(str(industry))
    return {
        "company_id": str(identity.get("issuer_id") or "").lower() or None,
        "tickers": [str(identity["ticker"])] if identity.get("ticker") else [],
        "name": identity.get("name"),
        "industry": industry,
        "description": position.get("description") or position.get("issuer_name"),
        "products": products,
        "segments": [str(v) for v in (position.get("segments") or []) if v],
        "commodities": [str(v) for v in (position.get("commodities") or position.get("commodity_inputs") or []) if v],
        "customers": [str(v) for v in (position.get("customers") or []) if v],
        "suppliers": [str(v) for v in (position.get("suppliers") or []) if v],
        "geography_sales": geography,
        "geography_production": [str(v) for v in (position.get("geography_production") or []) if v],
        "dependencies": [str(v) for v in (position.get("dependencies") or []) if v],
    }


def _lifecycle_label(event: dict[str, Any], snapshot: dict[str, Any], verification: dict[str, Any]) -> tuple[str, str]:  # pylint: disable=too-many-return-statements
    """Return (lifecycle_status, lifecycle_label) distinguishing rumor/proposal/enacted/suspended states."""
    explicit = str(snapshot.get("lifecycle_status") or event.get("lifecycle_status") or "")
    status = infer_lifecycle_status(title=str(snapshot.get("title") or event.get("title") or ""), text=str(snapshot.get("summary") or ""), explicit=explicit or None)
    claims = snapshot.get("claims") or []
    discovery_only = bool(claims) and all(bool(c.get("discovery_only")) for c in claims if isinstance(c, dict))
    if discovery_only or verification.get("verification_status") == "discovery_only":
        return status, "rumor_or_unverified_report"
    if status == "proposed":
        return status, "proposal_not_enacted"
    if status in ("enacted", "formally_adopted"):
        return status, "enacted_or_adopted_not_yet_fully_effective"
    if status == "effective":
        return status, "effective"
    if status == "suspended":
        return status, "suspended"
    if status in ("resolved", "expired", "reversed", "superseded"):
        return status, "ended_resolution_or_reversal"
    return status, status or "announced"


def _geo_items(events: list[dict[str, Any]] | None, positions: list[dict[str, Any]] | None, as_of: datetime) -> dict[str, Any]:
    """Build geopolitical/regulatory items from supplied events only (no file scanning)."""
    if events is None:
        return {
            "status": "unavailable",
            "reason": "events_not_supplied_to_environment_builder; no unrelated files were scanned",
            "items": [],
            "missing_evidence": ["event list not supplied by orchestrator"],
        }
    as_of_iso = as_of.astimezone(UTC).isoformat().replace("+00:00", "Z")
    items: list[dict[str, Any]] = []
    skipped_after_cutoff = 0
    for raw_event in events:
        if not isinstance(raw_event, dict):
            continue
        title = str(raw_event.get("title") or "")
        text = " ".join(str(raw_event.get(k) or "") for k in ("title", "summary", "text", "raw_text"))
        category = str(raw_event.get("event_category") or classify_event_category(title=title, text=text))
        if category not in _GEO_CATEGORIES and not any(keyword in text.lower() for keyword in _GEO_KEYWORDS):
            continue
        # point_in_time_event only reconstructs versioned registry events; bare
        # supplied events (no versions) are used as-is at this cutoff.
        snapshot = point_in_time_event(raw_event, as_of=as_of_iso) if raw_event.get("versions") else dict(raw_event)
        if snapshot is None:
            skipped_after_cutoff += 1
            continue
        verification = verify_event(snapshot, as_of=as_of_iso)
        lifecycle_status, lifecycle_label = _lifecycle_label(raw_event, snapshot, verification)
        parameters = snapshot.get("parameters") if isinstance(snapshot.get("parameters"), dict) else {}
        effective_date = snapshot.get("effective_date") or parameters.get("effective_date")
        expiration_date = snapshot.get("expiration_date") or parameters.get("expiration_date")
        channels = channels_for_event(snapshot)
        mechanisms = [str(c.get("mechanism")) for c in channels if c.get("mechanism")]
        verified_primary = str(verification.get("verification_status") or "").startswith("verified")
        affected: list[dict[str, Any]] = []
        for position in positions or []:
            if not isinstance(position, dict):
                continue
            company = _company_context(position)
            identity = _position_identity(position)
            try:
                geo = assess_event_geopolitical_exposure(snapshot, company)
            except (ProviderError, ValueError, KeyError, TypeError):
                geo = {"applicability_status": "unresolved_applicability", "reasons": ["geopolitical assessment unavailable"]}
            detail = str(geo.get("applicability_status") or "unresolved_applicability")
            # A direct entity mention surfaces the holding as unresolved when the
            # legal/product scope itself is not established (never as verified).
            entity_texts = {str(e).strip().lower() for e in (snapshot.get("entities") or []) if str(e).strip()}
            identity_texts = {str(v).strip().lower() for v in (identity.get("issuer_id"), identity.get("ticker"), identity.get("name"), position.get("name"), position.get("issuer_name")) if v}
            if detail == "no_supported_applicability" and entity_texts & identity_texts:
                detail = "direct_entity_mention_scope_unresolved"
                geo = {**geo, "reasons": [*(geo.get("reasons") or []), "event names this issuer, but product/legal scope for this company is not established by the supplied evidence"]}
            verified_primary = str(verification.get("verification_status") or "").startswith("verified")
            if detail == "direct_legal_applicability_likely" and verified_primary:
                applicability = "verified"
            elif detail == "direct_legal_applicability_likely":
                applicability = "unresolved"
            elif detail in ("indirect_customer_exposure", "supply_chain_exposure"):
                applicability = "indirect"
            elif detail == "no_supported_applicability":
                applicability = "no_supported_applicability"
            else:
                applicability = "unresolved"
            if applicability == "no_supported_applicability":
                continue
            affected.append(
                {
                    "issuer_id": identity["issuer_id"],
                    "ticker": identity["ticker"],
                    "name": identity["name"],
                    "applicability": applicability,
                    "applicability_detail": detail,
                    "company_specific_applicability_verified": applicability == "verified",
                    "reasons": list(geo.get("reasons") or []),
                    "evidence": "assess_event_geopolitical_exposure + verify_event",
                }
            )
        timeline_rows: list[dict[str, Any]] = []
        if snapshot.get("versions"):
            try:
                timeline = event_timeline(snapshot, as_of=as_of_iso)
                timeline_rows = [
                    {"version_id": row.get("version_id"), "known_at": row.get("known_at"), "lifecycle_status": row.get("lifecycle_status"), "change_kind": row.get("change_kind")}
                    for row in (timeline.get("timeline") or [])
                    if isinstance(row, dict)
                ]
            except (ProviderError, ValueError, KeyError, TypeError):
                timeline_rows = []
        try:
            freshness = freshness_action(snapshot, now=as_of_iso)
        except (ProviderError, ValueError, KeyError, TypeError):
            freshness = {"action": "unknown"}
        claims = snapshot.get("claims") if isinstance(snapshot.get("claims"), list) else []
        discovery_only = bool(claims) and all(bool(c.get("discovery_only")) for c in claims if isinstance(c, dict))
        established = bool(verification.get("supports_material_event_claim")) and not discovery_only and lifecycle_label not in ("rumor_or_unverified_report", "proposal_not_enacted")
        items.append(
            {
                "event_id": snapshot.get("canonical_event_id") or snapshot.get("event_id") or raw_event.get("canonical_event_id") or raw_event.get("event_id"),
                "title": snapshot.get("title") or title,
                "category": category,
                "event_family": snapshot.get("event_family") or raw_event.get("event_family"),
                "lifecycle_status": lifecycle_status,
                "lifecycle_label": lifecycle_label,
                "effective_date": str(effective_date)[:10] if effective_date else None,
                "implementation_date": str(effective_date)[:10] if effective_date else None,
                "expiration_date": str(expiration_date)[:10] if expiration_date else None,
                "verification_status": verification.get("verification_status"),
                "established_fact": established,
                "evidence_basis": "verified_numeric" if established and verified_primary else ("unresolved_applicability" if "unresolved" in lifecycle_label else "qualitative_only"),
                "discovery_only": discovery_only,
                "jurisdictions": snapshot.get("jurisdictions") or [],
                "entities": snapshot.get("entities") or [],
                "products": snapshot.get("products") or [],
                "mechanism": mechanisms,
                "mechanism_text": "; ".join(mechanisms) if mechanisms else "Economic mechanism must be established from evidence before quantification.",
                "affected_holdings": affected,
                "unresolved_applicability_holdings": [row["issuer_id"] for row in affected if row["applicability"] == "unresolved"],
                "timeline": timeline_rows,
                "freshness_action": freshness.get("action"),
                "source": {
                    "publisher_count_claims": len(claims),
                    "independent_source_count": snapshot.get("independent_source_count") or verification.get("independent_source_count"),
                    "verification": verification.get("verification_status"),
                    "provenance": verification.get("provenance") if isinstance(verification.get("provenance"), dict) else {},
                },
                "note": (
                    "Discovery-only or unverified reporting is not promoted to an established fact."
                    if not established
                    else "Event is supported by the cited verification; company applicability above still distinguishes verified from unresolved."
                ),
            }
        )
    items.sort(key=lambda row: str(row.get("event_id") or row.get("title") or ""))
    return {
        "status": "available" if items else "available_no_relevant_events",
        "items": items,
        "relevant_count": len(items),
        "supplied_count": len([e for e in events if isinstance(e, dict)]),
        "skipped_known_after_as_of": skipped_after_cutoff,
        "missing_evidence": (["no supplied events matched geopolitical/regulatory categories"] if not items else []),
    }


def _commodity_rows(report: dict[str, Any], market_data: Any, as_of: datetime) -> list[dict[str, Any]]:
    """Collect commodity/FX observations actually present in conditions or market data."""

    def walk(node: Any, key: str, depth: int, out: list[dict[str, Any]]) -> None:
        if depth > 7:
            return
        fields = _leaf_fields(node)
        if fields is not None and isinstance(node, dict) and any(k in node for k in ("value", "latest", "yoy", "current_value")):
            ind = _normalize_leaf(
                region="commodities_fx",
                key=key,
                node=node,
                panel_category="commodities",
                as_of=as_of,
                supplied_freshness={},
                cadences={},
                stale_series=set(),
            )
            if ind and (key in _COMMODITY_KEYS or str(fields.get("series_id") or "") in ("DCOILBRENTEU", "DCOILWTICO", "GOLDAMGBD228NLBM", "DEXUSEU", "DEXJPUS", "DEXCHUS")):
                out.append(ind)
            return
        if isinstance(node, dict):
            for child_key, child_value in sorted(node.items(), key=lambda item: str(item[0])):
                walk(child_value, str(child_key), depth + 1, out)
        elif isinstance(node, list):
            for item in node:
                walk(item, key, depth + 1, out)

    rows: list[dict[str, Any]] = []
    market_view: dict[str, Any] = {}
    if isinstance(market_data, dict):
        for key in ("commodities", "commodity_prices"):
            if isinstance(market_data.get(key), dict):
                market_view[key] = market_data[key]
    for container in (market_view, report):
        if isinstance(container, dict):
            walk(container, "root", 0, rows)
    # De-duplicate by canonical(series/key): prefer the market_data occurrence (first seen).
    by_id: dict[str, dict[str, Any]] = {}
    for row in rows:
        series = str(row.get("series_id") or "")
        canonical = row["key"]
        if series == "DCOILWTICO":
            canonical = "wti_crude"
        elif series == "DCOILBRENTEU":
            canonical = "brent_crude"
        elif series == "DEXUSEU":
            canonical = "usd_per_eur"
        row = dict(row)
        supplied_key = row["key"]
        row["key"] = canonical
        row["indicator_id"] = f"commodities_fx.{canonical}"
        row["region"] = "commodities_fx"
        if supplied_key != canonical:
            row["supplied_key"] = supplied_key
        if canonical == "wti_crude" and supplied_key == "brent_oil":
            row["label_note"] = "Supplied label 'brent_oil' conflicts with the WTI series id; the series id governs and the conflict is preserved."
        by_id.setdefault(canonical, row)
    return [by_id[key] for key in sorted(by_id)]


def _contradictions(regions: dict[str, Any], sector_cycles: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Detect deterministic contradictory-signal combinations from normalized indicators."""
    lookup: dict[tuple[str, str], dict[str, Any]] = {}
    for region, payload in regions.items():
        for ind in payload.get("indicators") or []:
            lookup[(region, ind["key"])] = ind

    def get(region: str, key: str) -> dict[str, Any] | None:
        row = lookup.get((region, key))
        return row if row and row.get("status") == "available" else None

    def value(region: str, key: str) -> float | None:
        row = get(region, key)
        return row.get("value") if row else None

    def falling(region: str, key: str) -> bool:
        row = get(region, key)
        return bool(row and row.get("direction") == "falling" and row.get("material_change"))

    def rising(region: str, key: str) -> bool:
        row = get(region, key)
        return bool(row and row.get("direction") == "rising" and row.get("material_change"))

    rows: list[dict[str, Any]] = []

    def add(cid: str, title: str, description: str, indicators: list[str]) -> None:
        rows.append({"id": cid, "title": title, "description": description, "indicator_ids": indicators, "basis": "observable_bands_and_directions_only; not a probability"})

    for region in ("us", "europe", "asia", "global"):
        ind_down = falling(region, "industrial_production_yoy")
        growth_down = bool(
            get(region, "industrial_production_yoy")
            and (get(region, "industrial_production_yoy") or {}).get("value") is not None
            and float((get(region, "industrial_production_yoy") or {}).get("value")) < 0
        )
        if falling(region, "headline_cpi_yoy") and (ind_down or growth_down) and region == "us":
            add(
                "disinflation_with_weakening_activity_us",
                "Inflation falling while activity weakens (US)",
                "Headline inflation is falling materially while industrial production is weakening/contracting; disinflation here coincides with softness rather than only supply normalization.",
                ["us.headline_cpi_yoy", "us.industrial_production_yoy"],
            )
        if falling(region, "headline_cpi_yoy") and (rising(region, "ten_year_real_yield") or rising(region, "real_yield_10y")) and region == "us":
            add(
                "disinflation_with_rising_real_yields_us",
                "Inflation falling while real yields rise (US)",
                "Inflation is falling materially while real yields rise materially; price-pressure and financial-conditions signals point in opposite directions.",
                ["us.headline_cpi_yoy", "us.ten_year_real_yield"],
            )
        curve = value(region, "slope_10y_2y")
        if curve is None:
            curve = value(region, "curve_10y_2y")
        unemp = value(region, "unemployment_rate")
        if curve is not None and curve < 0 and unemp is not None and unemp < 5.0 and region == "us":
            add(
                "inverted_curve_with_resilient_labor_us",
                "Inverted curve while unemployment remains low (US)",
                "The 10Y-2Y curve is inverted (observable band) while unemployment remains below 5%; curve and labor signals conflict and neither is a probability.",
                ["us.slope_10y_2y", "us.unemployment_rate"],
            )
    hy = get("us", "hy_oas") or get("global", "hy_credit_spread")
    market = regions.get("us", {}).get("market_risk") or {}
    equity_6m = market.get("basket_equal_weight_6m_usd_proxy_return")
    if hy and hy.get("direction") == "rising" and hy.get("material_change") and isinstance(equity_6m, (int, float)) and equity_6m > 0:
        add(
            "credit_spreads_widening_while_equities_rally",
            "Credit spreads widening while equity proxies rally",
            "High-yield spreads are widening materially while the regional equity proxy basket is positive over 6 months; credit and equity signals conflict.",
            [hy["indicator_id"]],
        )
    nfci = get("us", "nfci") or get("global", "financial_conditions")
    if nfci and nfci.get("direction") == "rising" and nfci.get("material_change") and isinstance(equity_6m, (int, float)) and equity_6m > 0:
        add(
            "financial_conditions_tightening_while_equities_rally",
            "Financial conditions tightening while equities rally",
            "NFCI is rising materially (tightening) while equity proxies rally; liquidity and price signals conflict.",
            [nfci["indicator_id"]],
        )
    vix = get("global", "vix_close")
    if vix and vix.get("band") in ("calm_observable", "normal_observable") and hy and hy.get("direction") == "rising" and hy.get("material_change"):
        add(
            "calm_volatility_with_widening_credit",
            "Calm equity volatility while credit spreads widen",
            "VIX sits in a calm/normal observable band while high-yield spreads widen materially.",
            ["global.vix_close", hy["indicator_id"]],
        )
    sentiment = get("us", "consumer_sentiment")
    retail = get("us", "retail_sales_yoy")
    sentiment_value = _num(sentiment.get("value")) if sentiment else None
    retail_value = _num(retail.get("value")) if retail else None
    weak_sentiment_positive_retail = sentiment_value is not None and sentiment_value < 80 and retail_value is not None and retail_value > 0
    if sentiment and retail and weak_sentiment_positive_retail:
        add(
            "weak_sentiment_with_positive_retail_sales_us",
            "Weak sentiment while retail sales remain positive (US)",
            "Consumer sentiment is in the weak observable band while retail sales YoY remains positive; survey and spending signals conflict.",
            ["us.consumer_sentiment", "us.retail_sales_yoy"],
        )
    for sector in sector_cycles:
        if sector.get("market_price_label") == "strong_relative_price" and sector["operating_cycle"]["classification"] == "contraction":
            add(
                f"sector_price_strong_operating_contracting_{sector['sector_id']}",
                f"{sector['sector']} price strength without operating confirmation",
                "Relative price performance is strong while the operating cycle is contracting; price alone is not treated as fundamental improvement.",
                [f"sector:{sector['sector_id']}"],
            )
    rows.sort(key=lambda row: row["id"])
    return rows


def _previous_map(previous_environment: dict[str, Any] | None, as_of: datetime) -> tuple[dict[str, dict[str, Any]], str]:
    """Build {indicator_id: row} from a previous briefing environment or a conditions report."""
    if not isinstance(previous_environment, dict) or not previous_environment:
        return {}, "no_previous_environment_supplied"
    regions = previous_environment.get("regions")
    if isinstance(regions, dict):
        mapping: dict[str, dict[str, Any]] = {}
        for _region, payload in regions.items():
            if isinstance(payload, dict):
                for ind in payload.get("indicators") or []:
                    if isinstance(ind, dict) and ind.get("indicator_id"):
                        mapping[str(ind["indicator_id"])] = ind
            elif isinstance(payload, list):
                for ind in payload:
                    if isinstance(ind, dict) and ind.get("indicator_id"):
                        mapping[str(ind["indicator_id"])] = ind
        if mapping or regions:
            return mapping, "previous_briefing_environment"
    if isinstance(previous_environment.get("regional_conditions"), dict):
        collected: dict[str, dict[str, Any]] = {}
        panels = previous_environment["regional_conditions"]
        for region, node in panels.items():
            region_key = _REGION_ALIASES.get(str(region).lower(), str(region).lower())
            for ind in _collect_region_indicators(region_key, node, as_of=as_of, supplied_freshness={}, cadences={}, stale_series=set()):
                collected[ind["indicator_id"]] = ind
        return collected, "previous_conditions_report"
    return {}, "previous_environment_unrecognized_shape"


def _changes(regions: dict[str, Any], previous_environment: dict[str, Any] | None, as_of: datetime) -> dict[str, Any]:
    """Compare current indicators with the previous environment using contract change statuses."""
    previous_map, basis = _previous_map(previous_environment, as_of)
    items: list[dict[str, Any]] = []
    material_changes: list[dict[str, Any]] = []
    all_indicators: list[dict[str, Any]] = []
    for region in sorted(regions):
        all_indicators.extend(regions[region].get("indicators") or [])
    for ind in sorted(all_indicators, key=lambda row: row["indicator_id"]):
        prev = previous_map.get(ind["indicator_id"])
        current_value = ind.get("value") if ind.get("status") == "available" else None
        prev_value = prev.get("value") if prev and prev.get("status") in (None, "available") else None
        if prev is not None and prev.get("status") == "unavailable":
            prev_value = None
        if ind.get("status") != "available":
            status = "unavailable"
        elif prev is None:
            status = "newly_observed"
        elif prev.get("status") == "unavailable" or prev_value is None:
            status = "recovered"
        elif current_value is None or prev_value is None:
            status = "unavailable"
        elif ind.get("date") and prev.get("date") and str(ind["date"]) == str(prev["date"]) and current_value != prev_value:
            status = "revised"
        elif current_value == prev_value:
            status = "unchanged"
        else:
            defn_change = current_value - prev_value
            threshold = _def_for(ind["key"]).get("material_change")
            if isinstance(threshold, (int, float)) and abs(defn_change) < float(threshold):
                status = "unchanged"
            elif ind.get("good_direction") == "down":
                status = "improved" if defn_change < 0 else "deteriorated"
            elif ind.get("good_direction") == "up":
                status = "improved" if defn_change > 0 else "deteriorated"
            else:
                status = "revised"
        ind["change_status"] = status
        item = {
            "indicator_id": ind["indicator_id"],
            "region": ind["region"],
            "category": ind["category"],
            "status": status,
            "previous_value": prev_value,
            "previous_date": prev.get("date") if prev else None,
            "current_value": current_value,
            "current_date": ind.get("date"),
            "change": round(current_value - prev_value, 6) if current_value is not None and prev_value is not None else ind.get("change"),
            "material": bool(ind.get("material_change") and status in ("improved", "deteriorated", "recovered", "revised")),
            "basis": "previous_observation_in_supplied_conditions" if prev is None and ind.get("previous_value") is not None else basis,
        }
        items.append(item)
        if item["material"] or (prev is None and basis == "no_previous_environment_supplied" and ind.get("material_change")):
            entry = dict(item)
            entry["material"] = True
            material_changes.append(entry)
    counts: dict[str, int] = {}
    for item in items:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    return {
        "baseline": basis,
        "status_counts": {key: counts[key] for key in sorted(counts) if key in CHANGE_STATUSES},
        "items": items,
        "material_changes": material_changes,
        "note": "Materiality uses the supplied previous observation and the thresholds in data/briefing/indicator_bands.json; unavailable never counts as unchanged.",
    }


def _load_conditions_report(  # pylint: disable=too-many-return-statements
    *,
    conditions_report: dict | None,
    conditions_path: str | Path | None,
    offline: bool,
    refresh: bool,
    http: Any,
    fred_api_key: str | None,
    market_data: dict | None,
    cache_dir: str | Path | None,
    as_of: datetime,
) -> tuple[dict[str, Any] | None, dict[str, Any], str]:
    """Resolve the conditions report under offline/refresh semantics; returns (report, source_info, reason)."""
    if isinstance(conditions_report, dict) and conditions_report:
        return conditions_report, {"kind": "supplied_conditions_report", "source": conditions_report.get("source")}, ""
    path_value = conditions_path
    if path_value is None and cache_dir is not None:
        candidate = Path(cache_dir) / "conditions.json"
        if candidate.is_file():
            path_value = candidate
    if path_value is not None:
        path = Path(path_value)
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return None, {"kind": "cached_conditions_file", "path": str(path)}, f"cached conditions file could not be read ({exc.__class__.__name__}); conditions unavailable rather than substituted"
        if isinstance(payload, dict):
            return payload, {"kind": "cached_conditions_file", "path": str(path), "source": payload.get("source")}, ""
        return None, {"kind": "cached_conditions_file", "path": str(path)}, "cached conditions file does not contain a JSON object; conditions unavailable"
    if refresh and not offline:
        client = http
        if client is None:
            client = CachedHttpClient(cache_dir=Path(cache_dir) if cache_dir is not None else None)
        try:
            report = build_production_conditions(client, as_of, api_key=fred_api_key, market=market_data if isinstance(market_data, dict) else None)
        except (ProviderError, ValueError, TypeError) as exc:
            return (
                None,
                {"kind": "live_refresh_failed", "source": "production_live"},
                f"live conditions refresh failed ({exc.__class__.__name__}: {exc}); conditions unavailable, no fixture substitution",
            )
        if isinstance(report, dict):
            return report, {"kind": "live_refresh", "source": report.get("source")}, ""
        return None, {"kind": "live_refresh_failed"}, "live conditions refresh returned no report"
    if refresh and offline:
        return (
            None,
            {"kind": "offline_refresh_suppressed", "source": None},
            "refresh=True was suppressed because offline=True; no live acquisition was attempted and no cached/supplied conditions were provided",
        )
    return None, {"kind": "none_supplied", "source": None}, "no conditions report, conditions path or cached conditions supplied; conditions unavailable rather than neutral or demonstration fixtures"


def build_environment(  # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals,too-many-branches,too-many-statements
    *,
    conditions_report: dict | None = None,
    conditions_path: str | Path | None = None,
    as_of: Any = None,
    offline: bool = True,
    refresh: bool = False,
    http: Any = None,
    fred_api_key: str | None = None,
    previous_environment: dict | None = None,
    portfolio_positions: list[dict] | None = None,
    events: list[dict] | None = None,
    market_data: dict | None = None,
    cache_dir: str | Path | None = None,
    timezone_name: str = DEFAULT_TIMEZONE,
) -> dict[str, Any]:
    """Build the macro/sector/geopolitical/commodity environment for one analytical cutoff.

    Offline (default) uses only the supplied or cached conditions report; missing
    evidence is explicit ``unavailable`` and is never replaced by demonstration
    fixtures or neutral defaults. With ``refresh=True`` and ``offline=False`` the
    existing production conditions builder is called through ``http`` (or a cached
    HTTP client rooted at ``cache_dir``).
    """
    as_of_dt = _as_of(as_of, timezone_name)
    as_of_iso = as_of_dt.astimezone(UTC).isoformat().replace("+00:00", "Z")
    report, source_info, load_reason = _load_conditions_report(
        conditions_report=conditions_report,
        conditions_path=conditions_path,
        offline=offline,
        refresh=refresh,
        http=http,
        fred_api_key=fred_api_key,
        market_data=market_data,
        cache_dir=cache_dir,
        as_of=as_of_dt,
    )
    report = report if isinstance(report, dict) else {}
    report_as_of_raw = report.get("as_of")
    report_as_of = parse_datetime(report_as_of_raw) if report_as_of_raw else None
    supplied_freshness = report.get("series_freshness") if isinstance(report.get("series_freshness"), dict) else {}
    cadences = report.get("series_cadence_days") if isinstance(report.get("series_cadence_days"), dict) else {}
    stale_series_set = {str(s) for s in (report.get("stale_series") or []) if isinstance(s, str)}
    missing_series = [str(s) for s in (report.get("missing_series") or []) if isinstance(s, str)]

    panels_raw = report.get("regional_conditions") if isinstance(report.get("regional_conditions"), dict) else {}
    if not panels_raw and isinstance(report.get("regions"), dict):
        panels_raw = report["regions"]
    panels: dict[str, Any] = {}
    for region_key, node in panels_raw.items():
        canonical = _REGION_ALIASES.get(str(region_key).lower(), str(region_key).lower())
        if canonical in ("builder", "as_of"):
            continue
        panels[canonical] = node
    # Ensure the three required macro geographies are always represented explicitly.
    for required in ("us", "europe", "asia"):
        panels.setdefault(required, None)

    regions: dict[str, Any] = {}
    all_missing: list[str] = []
    latest_dates: list[str] = []
    report_postdates_cutoff = bool(report_as_of and report_as_of > as_of_dt)
    report_older_than_cutoff = bool(report_as_of and report_as_of.date() < as_of_dt.date())
    refusal_reason = (
        f"conditions report as_of {report_as_of.isoformat()} postdates analytical cutoff {as_of_dt.isoformat()}; future evidence refused rather than presented as historical"
        if report_postdates_cutoff
        else None
    )
    if refusal_reason:
        panels = {region: None for region in panels}
    for region in sorted(panels):
        node = panels[region]
        indicators: list[dict[str, Any]] = []
        if isinstance(node, dict):
            indicators = _collect_region_indicators(region, node, as_of=as_of_dt, supplied_freshness=supplied_freshness, cadences=cadences, stale_series=stale_series_set)
        present_keys = {ind["key"] for ind in indicators}
        # Alias-normalize slope keys across minimal/rich shapes for expected-core checks.
        if "curve_10y_2y" in present_keys:
            present_keys.add("slope_10y_2y")
        if "hy_credit_spread" in present_keys:
            present_keys.add("hy_oas")
        if "real_yield_10y" in present_keys:
            present_keys.add("ten_year_real_yield")
        if "financial_conditions" in present_keys:
            present_keys.add("nfci")
        indicators.extend(_expected_unavailable(region, present_keys))
        indicators.sort(key=lambda row: row["indicator_id"])
        available = [ind for ind in indicators if ind["status"] == "available"]
        for ind in available:
            if ind.get("date"):
                latest_dates.append(str(ind["date"]))
        by_category: dict[str, list[str]] = {}
        for ind in indicators:
            by_category.setdefault(ind["category"], []).append(ind["indicator_id"])
        missing_region = [ind["indicator_id"] for ind in indicators if ind["status"] != "available"]
        all_missing.extend(missing_region)
        if report_older_than_cutoff and available:
            # A cached report older than the cutoff cannot be presented as current:
            # downgrade fresh labels by one step and record the reason per region.
            for ind in available:
                if ind["freshness"] == "fresh":
                    ind["freshness"] = "stale"
                    ind["stale"] = True
                    ind["freshness_note"] = "cached conditions report predates the analytical cutoff; labelled stale rather than current"
        market_risk_node = node.get("market_risk") if isinstance(node, dict) else None
        region_status = "unavailable" if not available else ("available" if not missing_region else "partial")
        implications: list[str] = []
        for ind in available:
            if ind.get("material_change"):
                implications.extend(ind.get("implications") or [])
        regions[region] = {
            "region": region,
            "status": region_status,
            "indicators": indicators,
            "by_category": {key: by_category[key] for key in sorted(by_category)},
            "market_risk": _market_risk_summary(market_risk_node),
            "implications": implications[:20],
            "missing_evidence": missing_region,
            "source_status": (node.get("status") if isinstance(node, dict) else None),
        }

    volatility_rows = _volatility_indicators(report, market_data, as_of_dt)
    if volatility_rows:
        global_region = regions.setdefault(
            "global", {"region": "global", "status": "unavailable", "indicators": [], "by_category": {}, "market_risk": _market_risk_summary(None), "implications": [], "missing_evidence": []}
        )
        existing_ids = {ind["indicator_id"] for ind in global_region.get("indicators") or []}
        for row in volatility_rows:
            if row["indicator_id"] not in existing_ids:
                global_region["indicators"].append(row)
        global_region["indicators"].sort(key=lambda row: row["indicator_id"])
        global_region["status"] = "available" if any(r["status"] == "available" for r in global_region["indicators"]) else global_region.get("status", "unavailable")

    sector_block = report.get("sector_conditions") if isinstance(report.get("sector_conditions"), dict) else {}
    sectors_raw = sector_block.get("sectors") if isinstance(sector_block, dict) else []
    sector_entries: list[dict[str, Any]] = []
    if isinstance(sectors_raw, dict):
        sector_entries = [v for _k, v in sorted(sectors_raw.items()) if isinstance(v, dict)]
    elif isinstance(sectors_raw, list):
        sector_entries = [v for v in sectors_raw if isinstance(v, dict)]
    sector_cycles = [_sector_cycle(entry, portfolio_positions, as_of_dt) for entry in sector_entries]
    sector_cycles.sort(key=lambda row: (row["sector_id"], row["sector"]))
    breadth = sector_block.get("market_summary", {}).get("breadth_above_200d") if isinstance(sector_block.get("market_summary"), dict) else None
    if isinstance(breadth, (int, float)):
        # Equity breadth is reported only because reliable sector-proxy breadth was supplied.
        breadth_row = {
            "indicator_id": "global.equity_breadth_above_200d",
            "region": "global",
            "key": "equity_breadth_above_200d",
            "label": "Equity breadth above 200-day average (sector proxies)",
            "category": "equity_breadth",
            "status": "available",
            "value": round(float(breadth), 6),
            "unit": "share of sector proxies",
            "date": sector_block.get("observation_date"),
            "observation_date": sector_block.get("observation_date"),
            "previous_value": None,
            "previous_date": None,
            "change": None,
            "direction": "unknown",
            "material_change": False,
            "material_change_reason": "breadth is a cross-sectional share at one date; no previous breadth supplied",
            "freshness": "fresh" if not report_older_than_cutoff else "stale",
            "age_days": None,
            "stale": bool(report_older_than_cutoff),
            "band": "insufficient_sample_or_no_band_rule",
            "band_basis": "sector proxy breadth supplied in sector_conditions.market_summary",
            "probability_basis": None,
            "series_id": None,
            "source": sector_block.get("sources") if isinstance(sector_block.get("sources"), dict) else {},
            "implications": ["Breadth describes sector-proxy participation only; it is not operating-fundamental evidence."],
            "missing_evidence": [],
        }
        global_region = regions.setdefault(
            "global", {"region": "global", "status": "available", "indicators": [], "by_category": {}, "market_risk": _market_risk_summary(None), "implications": [], "missing_evidence": []}
        )
        if breadth_row["indicator_id"] not in {r["indicator_id"] for r in global_region["indicators"]}:
            global_region["indicators"].append(breadth_row)
            global_region["indicators"].sort(key=lambda row: row["indicator_id"])

    commodities_fx = _commodity_rows(report, market_data, as_of_dt)
    geo = _geo_items(events, portfolio_positions, as_of_dt)
    contradictions = _contradictions(regions, sector_cycles)
    changes = _changes(regions, previous_environment, as_of_dt)

    available_count = sum(1 for payload in regions.values() for ind in payload.get("indicators") or [] if ind.get("status") == "available")
    total_count = sum(len(payload.get("indicators") or []) for payload in regions.values())
    stale_ids = [ind["indicator_id"] for payload in regions.values() for ind in payload.get("indicators") or [] if ind.get("stale")]
    if not report or available_count == 0:
        status = "unavailable"
    elif missing_series or stale_ids or all_missing:
        status = "partial"
    else:
        status = "available"
    latest_observation = max(latest_dates) if latest_dates else None
    report_age_days = (as_of_dt.date() - report_as_of.date()).days if report_as_of else None
    freshness_summary = {
        "status": ("unavailable" if status == "unavailable" else ("stale" if (stale_ids or report_older_than_cutoff) and available_count else status)),
        "as_of": as_of_iso,
        "report_as_of": report_as_of.date().isoformat() if report_as_of else None,
        "report_age_days": report_age_days,
        "report_older_than_cutoff": report_older_than_cutoff,
        "report_postdates_cutoff": report_postdates_cutoff,
        "latest_observation_date": latest_observation,
        "stale_series_supplied": sorted(stale_series_set),
        "missing_series_supplied": missing_series,
        "stale_indicator_ids": sorted(stale_ids),
        "unavailable_indicator_ids": sorted(set(all_missing)),
        "available_indicator_count": available_count,
        "total_indicator_count": total_count,
        "reason": refusal_reason
        or load_reason
        or (
            "cached report predates cutoff; freshness recomputed versus cutoff"
            if report_older_than_cutoff
            else "freshness recomputed versus cutoff from observation dates; supplied series freshness preserved per indicator"
        ),
    }
    missing_evidence: list[str] = []
    if refusal_reason:
        missing_evidence.append(refusal_reason)
    if load_reason:
        missing_evidence.append(load_reason)
    if missing_series:
        missing_evidence.append(f"missing_series:{','.join(missing_series)}")
    if all_missing:
        missing_evidence.append(f"unavailable core indicators ({len(set(all_missing))}): {', '.join(sorted(set(all_missing))[:20])}")
    if geo.get("status") == "unavailable":
        missing_evidence.extend(geo.get("missing_evidence") or [])
    for key in ("brent_crude", "wti_crude", "gold", "usd_per_eur"):
        if not any(row["indicator_id"].endswith(key) for row in commodities_fx):
            missing_evidence.append(f"commodity/FX not present in supplied evidence: {key}")
    implications_top: list[str] = []
    for payload in regions.values():
        implications_top.extend(payload.get("implications") or [])
    for row in sector_cycles:
        if row["classification"] in ("contracting", "slowing"):
            implications_top.append(f"Sector {row['sector']}: operating cycle {row['classification']} (operating evidence only) warrants demand/pricing monitoring for affected holdings.")
    if not implications_top:
        implications_top.append("No material directional implication can be stated from the supplied fresh evidence; unavailable/stale items above are not neutral.")
    limitations = [
        "Indicator bands are observable bands only (probability_basis=indicator_band_not_probability); they are never calibrated recession or crash probabilities.",
        "Monthly macro observations are dated at period start and published with lag; freshness uses frequency-aware thresholds and the supplied cadence where available.",
        "Sector operating proxies (FRED series / proxies) are not company revenues; sector ETF prices are market-price views and are kept strictly separate from operating fundamentals and valuation.",
        "Regional ETF market-risk proxies are USD-listed instruments; listing currency is not geographic economic exposure.",
        "Geopolitical items rely on supplied events and their verification status; discovery-only reporting is never promoted to an established fact and company applicability may remain unresolved.",
    ]
    if refusal_reason:
        limitations.append(refusal_reason)
    if offline:
        limitations.append("Offline mode: only supplied/cached conditions were used; no live acquisition was attempted.")
    source_value = first_present(report, "source") or source_info.get("source") or source_info.get("kind")
    return {
        "schema": "m7_6_environment_v1",
        "status": status,
        "as_of": as_of_iso,
        "timezone": timezone_name,
        "source": source_value,
        "source_detail": source_info,
        "report_status_supplied": report.get("status"),
        "freshness": freshness_summary,
        "regions": regions,
        "sector_cycles": sector_cycles,
        "geopolitical_regulatory": geo,
        "commodities_fx": commodities_fx,
        "contradictions": contradictions,
        "missing_evidence": missing_evidence,
        "changes": changes,
        "implications": implications_top[:40],
        "limitations": limitations,
        "indicator_band_policy": dict(INDICATOR_BAND_POLICY),
        "offline": bool(offline),
        "refresh": bool(refresh),
        "note": load_reason or "Environment built from supplied/cached production conditions; unavailable items are explicit and never neutral defaults.",
    }


def summarize_environment(environment: dict[str, Any]) -> dict[str, Any]:  # pylint: disable=too-many-branches,too-many-statements
    """Return concise executive hints derived from a built environment, with reasons.

    The label/hints are evidence summaries only: unknown/stale evidence yields
    ``uncertain``/``unknown`` rather than an invented benign state.
    """
    environment = environment if isinstance(environment, dict) else {}
    regions = environment.get("regions") if isinstance(environment.get("regions"), dict) else {}
    indicators = [ind for payload in regions.values() if isinstance(payload, dict) for ind in (payload.get("indicators") or []) if isinstance(ind, dict)]
    available = [ind for ind in indicators if ind.get("status") == "available"]
    reasons: list[str] = []
    improved = sum(
        1
        for ind in available
        if ind.get("material_change") and ((ind.get("good_direction") == "up" and ind.get("direction") == "rising") or (ind.get("good_direction") == "down" and ind.get("direction") == "falling"))
    )
    deteriorated = sum(
        1
        for ind in available
        if ind.get("material_change") and ((ind.get("good_direction") == "up" and ind.get("direction") == "falling") or (ind.get("good_direction") == "down" and ind.get("direction") == "rising"))
    )
    sector_cycles = environment.get("sector_cycles") if isinstance(environment.get("sector_cycles"), list) else []
    contracting_sectors = sum(1 for row in sector_cycles if isinstance(row, dict) and row.get("classification") in ("contracting", "slowing"))
    expanding_sectors = sum(1 for row in sector_cycles if isinstance(row, dict) and row.get("classification") in ("expanding", "potential_early_recovery"))
    contradictions = environment.get("contradictions") if isinstance(environment.get("contradictions"), list) else []
    freshness = environment.get("freshness") if isinstance(environment.get("freshness"), dict) else {}
    missing_share = 0.0
    if indicators:
        missing_share = 1.0 - (len(available) / len(indicators))
    stale_count = sum(1 for ind in available if ind.get("stale"))
    label = "uncertain"
    if not available:
        reasons.append("no available macro/sector evidence in the supplied environment")
    elif deteriorated >= 2 and deteriorated > improved and contracting_sectors >= expanding_sectors:
        label = "contracting" if deteriorated >= 3 else "slowing"
        reasons.append(f"{deteriorated} materially deteriorating indicators versus {improved} improving")
    elif improved >= 2 and improved > deteriorated and expanding_sectors >= contracting_sectors:
        label = "expanding"
        reasons.append(f"{improved} materially improving indicators versus {deteriorated} deteriorating")
    elif deteriorated == 1 and improved == 0:
        label = "slowing"
        reasons.append("one materially deteriorating indicator and no offsetting material improvement")
    elif contracting_sectors > expanding_sectors and contracting_sectors >= 2:
        label = "slowing"
        reasons.append(f"{contracting_sectors} sector operating cycles are slowing/contracting versus {expanding_sectors} expanding/recovering")
    elif expanding_sectors > contracting_sectors and expanding_sectors >= 2:
        label = "expanding"
        reasons.append(f"{expanding_sectors} sector operating cycles are expanding/recovering versus {contracting_sectors} slowing/contracting")
    elif available:
        label = "stable"
        reasons.append("available indicators show no dominant material directional move")
    if contradictions:
        reasons.append(f"{len(contradictions)} contradictory-signal combination(s) detected; label confidence is reduced")
        if label in ("stable", "expanding") and len(contradictions) >= 2:
            label = "uncertain"
            reasons.append("multiple contradictions override a benign label")
    if missing_share >= 0.5 and available:
        label = "uncertain"
        reasons.append(f"missing/unavailable share {missing_share:.2f} is too high for a directional label")
    # Liquidity from NFCI-like indicators.
    liquidity = "unknown"
    liquidity_reasons: list[str] = []
    for ind in available:
        if ind.get("key") in ("nfci", "financial_conditions") and ind.get("value") is not None:
            if float(ind["value"]) > 0:
                liquidity = "tightening"
                liquidity_reasons.append(f"{ind['indicator_id']} is above zero (tightening vs historical average) at {ind['value']}")
            else:
                liquidity = "easing"
                liquidity_reasons.append(f"{ind['indicator_id']} is at/below zero (easing vs historical average) at {ind['value']}")
            break
    if not liquidity_reasons:
        liquidity_reasons.append("no NFCI/financial-conditions observation supplied; liquidity is unknown, not neutral")
    # Risk hint from vol/credit/curve bands.
    risk = "unknown"
    risk_reasons: list[str] = []
    elevated_bands = [
        ind for ind in available if str(ind.get("band") or "") in ("high", "elevated", "high_stress", "wide_spread_observable", "inverted_observable", "sahm_trigger_observable", "high_observable")
    ]
    if elevated_bands:
        risk = "elevated"
        risk_reasons.append("elevated observable bands present: " + ", ".join(ind["indicator_id"] for ind in elevated_bands[:5]))
    elif available:
        risk = "moderate_or_unknown"
        risk_reasons.append("no high observable stress band present, but absence of a band is not evidence of low risk")
    else:
        risk_reasons.append("insufficient available evidence to assess risk bands")
    if stale_count:
        risk_reasons.append(f"{stale_count} available indicator(s) are stale versus the cutoff")
    # Research confidence.
    if not available or missing_share >= 0.5 or stale_count >= 3 or freshness.get("status") == "unavailable":
        confidence = "low"
    elif missing_share >= 0.25 or stale_count >= 1 or contradictions:
        confidence = "medium_low"
    else:
        confidence = "medium"
    reasons.extend(liquidity_reasons)
    reasons.extend(risk_reasons)
    return {
        "label": label,
        "overall_label": label,
        "overall_environment_label": label,
        "risk_hint": risk,
        "risk_reasons": risk_reasons,
        "liquidity_hint": liquidity,
        "liquidity_reasons": liquidity_reasons,
        "research_confidence_hint": confidence,
        "confidence": confidence,
        "reasons": reasons,
        "improved_material_count": improved,
        "deteriorated_material_count": deteriorated,
        "contracting_sector_count": contracting_sectors,
        "expanding_sector_count": expanding_sectors,
        "contradiction_count": len(contradictions),
        "available_indicator_count": len(available),
        "unavailable_indicator_count": len(indicators) - len(available),
        "missing_share": round(missing_share, 6),
        "stale_indicator_count": stale_count,
        "probability_basis": PROBABILITY_BASIS,
        "note": "Hints are derived from observable bands/directions and freshness only; they are not probabilities or trade recommendations.",
    }


__all__ = ["build_environment", "summarize_environment"]
