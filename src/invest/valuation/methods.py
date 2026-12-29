"""Reusable valuation helpers: peer/relative methods, sensitivity and consistency support, assumption overlay."""

from __future__ import annotations

import copy
import re

from ..artifacts import iso_utc
from ..coercion import float_or_default, optional_text
from ..dependencies.factors import FactorKey
from ..errors import ValidationError
from .common import equity_bridge
from .consistency import (
    check_buybacks_financing,
    check_cash_taxes,
    check_currency_inflation,
    check_depreciation_capex,
    check_margin_conditions,
    check_reinvestment_and_roic,
    check_revenue_growth_vs_capacity,
    check_sbc_dilution,
    check_terminal_assumptions,
    check_working_capital,
)
from .forecasting import OPERATING_FORECAST_METRICS, validate_ai_forecast_proposal
from .general import peer_valuation
from .inputs import apply_capex_accounting_correction
from .metrics import classify_metric, tax_basis


def _ps_from_ev(enterprise_value: float, claims: dict) -> float:
    return equity_bridge(enterprise_value, claims, include_preferred_stock=True) / float(claims["diluted_shares"])


def select_adjustment_lines(lines: dict) -> dict:
    """Choose non-overlapping scenario financial-line adjustments to prevent double counting."""
    if not lines:
        return {}
    classes = {line: classify_metric(line) for line in lines}
    for preferred in ("ebit", "after_tax_income", "revenue"):
        chosen = {line: data for line, data in lines.items() if classes[line] == preferred}
        if chosen:
            return chosen
    # Fallback: keep only lines with non-zero annual impact.
    return {line: data for line, data in lines.items() if abs(sum(float(row.get("delta", 0.0)) for row in data.get("periods", []))) > 1e-12}


_MACRO_REVENUE_KEYS = ("revenue_growth_shift_y1", "revenue_growth_shift_y2")
_MACRO_MARGIN_KEYS = ("margin_shift_y1", "margin_shift_y2")
_MARGIN_METRIC_CLASSES = {"operating_expense", "ebitda", "d_and_a", "ebit", "pretax_income", "after_tax_income", "operating_margin"}


def _line_has_magnitude(line: dict) -> bool:
    values = line.get("values")
    if values is not None and any(abs(float(value)) > 1e-12 for value in values):
        return True
    return abs(float(line.get("year1_annual_delta") or 0.0)) > 1e-12


def _name_key(value) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().lower()).strip("_")


def _factor_identity(value) -> str | None:
    if isinstance(value, dict):
        canonical = value.get("canonical_id")
        if canonical:
            return str(canonical)
        try:
            return FactorKey.from_dict(value).canonical_id
        except ValidationError:
            return optional_text(value.get("factor_id") or value.get("id"))
    return optional_text(value)


def _line_family(financial_line: str | None, metric_class: str | None = None) -> str | None:
    """Map a statement line to the economic area a macro overlay channel can transmit through."""
    metric = metric_class or classify_metric(financial_line or "")
    if metric == "revenue":
        return "revenue"
    if metric in _MARGIN_METRIC_CLASSES:
        return "margin"
    text = str(financial_line or "").lower()
    if "revenue" in text or "sales" in text:
        return "revenue"
    if any(tag in text for tag in ("ebit", "operating_income", "net_income", "earnings", "income", "profit", "margin", "cogs", "cost_of_revenue", "operating_expense")):
        return "margin"
    return None


def _segment_ids(value) -> list[str]:
    if value is None:
        return []
    values = [value] if isinstance(value, str) else list(value)
    return sorted({str(item).strip().lower() for item in values if str(item).strip()})


def _basis_label(value) -> str | None:
    text = _name_key(value)
    return None if text in ("", "unknown") else text


def _timing(source: dict, fallback: dict | None = None) -> dict:
    """Normalise lag/duration/fade attributes, marking unknown units explicitly."""

    def pick(*keys):
        for key in keys:
            if source.get(key) is not None:
                return source[key]
            if fallback is not None and fallback.get(key) is not None:
                return fallback[key]
        return None

    lag = pick("lag_periods")
    lag_unit = "periods"
    if lag is None:
        lag = pick("lag_years")
        lag_unit = "years"
    duration = pick("duration_years")
    duration_unit = "years"
    if duration is None:
        duration = pick("duration_periods")
        duration_unit = "periods"
    lag = float_or_default(lag)
    duration = float_or_default(duration)
    return {
        "lag": lag,
        "lag_unit": lag_unit if lag is not None else None,
        "duration": duration,
        "duration_unit": duration_unit if duration is not None else None,
        "fade_years": float_or_default(pick("fade_years")),
        "known": lag is not None and duration is not None,
    }


def _channel_record(  # pylint: disable=too-many-arguments
    channel_id: str,
    source: str,
    label: str,
    *,
    factor: str | None = None,
    factor_specific: bool = True,
    mechanism: str | None = None,
    mechanism_specific: bool = True,
    segment_ids: list[str] | None = None,
    financial_line: str | None = None,
    metric_class: str | None = None,
    accounting_basis: str | None = None,
    timing: dict | None = None,
    keys: tuple[str, ...] | list[str] = (),
    evidence_ids: list[str] | None = None,
    delta: float = 0.0,
    delta_unit: str = "",
    overlap_group: str | None = None,
    estimation_method: str | None = None,
) -> dict:
    """One economic transmission channel with explicit unknown attributes left as ``None``."""
    segments = list(segment_ids or [])
    timing = timing or _timing({})
    return {
        "channel_id": channel_id,
        "source": source,
        "label": label,
        "factor": factor,
        "factor_known": bool(factor),
        "factor_specific": bool(factor) and factor_specific,
        "mechanism": mechanism,
        "mechanism_known": bool(mechanism),
        "mechanism_specific": bool(mechanism) and mechanism_specific,
        "segment_ids": segments,
        "segment_known": bool(segments),
        "financial_line": financial_line,
        "metric_class": metric_class,
        "line_family": _line_family(financial_line, metric_class),
        "accounting_basis": accounting_basis,
        "timing": timing,
        "timing_known": bool(timing.get("known")),
        "keys": list(keys),
        "evidence_ids": list(evidence_ids or []),
        "delta": float(delta or 0.0),
        "delta_unit": delta_unit,
        "overlap_group": overlap_group,
        "estimation_method": estimation_method,
    }


def _overlay_channels(overlay: dict) -> list[dict]:
    """Interpret a generic macro overlay as economic channels (coarse keys degrade gracefully)."""
    present = [key for key in (*_MACRO_REVENUE_KEYS, *_MACRO_MARGIN_KEYS) if key in overlay]
    claimed: set[str] = set()
    channels = []
    for raw in overlay.get("channels") or []:
        if not isinstance(raw, dict):
            continue
        financial_line = optional_text(raw.get("financial_line"))
        metric_class = optional_text(raw.get("metric_class")) or (classify_metric(financial_line) if financial_line else None)
        family = _line_family(financial_line, metric_class)
        keys = raw.get("keys") or raw.get("overlay_keys")
        if isinstance(keys, str):
            keys = [keys]
        if not keys:
            keys = _MACRO_REVENUE_KEYS if family == "revenue" else _MACRO_MARGIN_KEYS if family == "margin" else ()
        keys = [key for key in keys if key in present]
        if not keys:
            continue
        if financial_line is None:
            financial_line = "revenue" if any(key in _MACRO_REVENUE_KEYS for key in keys) else "ebit" if any(key in _MACRO_MARGIN_KEYS for key in keys) else None
            metric_class = metric_class or (classify_metric(financial_line) if financial_line else None)
        claimed.update(keys)
        channels.append(
            _channel_record(
                str(raw.get("channel_id") or raw.get("id") or f"overlay:{_name_key(financial_line or 'channel')}"),
                "overlay",
                str(raw.get("id") or raw.get("channel_id") or financial_line or "overlay_channel"),
                factor=_factor_identity(raw.get("factor") or raw.get("factor_id") or raw.get("cause_id")),
                mechanism=optional_text(raw.get("mechanism") or raw.get("economic_mechanism")),
                segment_ids=_segment_ids(raw.get("segment_ids") or raw.get("segment") or raw.get("segment_id")),
                financial_line=financial_line,
                metric_class=metric_class,
                accounting_basis=_basis_label(raw.get("accounting_basis") or raw.get("tax_basis")),
                timing=_timing(raw),
                keys=keys,
                delta=sum(float(overlay.get(key) or 0.0) for key in keys),
                delta_unit="overlay_native_shift",
            )
        )
    # Coarse keys are aggregate macro channels: they never claim a specific researched identity
    # unless the dependency explicitly uses the same generic label.
    for channel_id, factor, mechanism, financial_line, macro_keys in (
        ("overlay:macro:demand", "macro:demand", "macro_revenue_growth", "revenue", _MACRO_REVENUE_KEYS),
        ("overlay:macro:margin", "macro:margin", "macro_margin", "ebit", _MACRO_MARGIN_KEYS),
    ):
        keys = [key for key in macro_keys if key in present and key not in claimed]
        if not keys:
            continue
        channels.append(
            _channel_record(
                channel_id,
                "overlay",
                channel_id,
                factor=factor,
                factor_specific=False,
                mechanism=mechanism,
                mechanism_specific=False,
                financial_line=financial_line,
                metric_class=classify_metric(financial_line),
                timing=_timing({}),
                keys=keys,
                delta=sum(float(overlay.get(key) or 0.0) for key in keys),
                delta_unit="overlay_native_shift",
            )
        )
    return channels


def _dependency_channels(schedule: dict | None) -> list[dict]:
    """Build dependency channel records from schedule lines plus optional originating edge metadata."""
    channels = []
    for key, line in ((schedule or {}).get("lines") or {}).items():
        if not isinstance(line, dict) or not _line_has_magnitude(line):
            continue
        edge = line.get("edge") if isinstance(line.get("edge"), dict) else {}
        financial_line = str(line.get("financial_line") or key)
        metric_class = str(line.get("metric_class") or classify_metric(financial_line))
        delta = line.get("year1_annual_delta")
        if delta is None:
            values = line.get("values") or []
            delta = values[0] if values else 0.0
        evidence = line.get("evidence_ids") or line.get("supporting_evidence_ids") or edge.get("supporting_evidence_ids") or []
        channels.append(
            _channel_record(
                f"dependency:{str(key).lower()}",
                "dependency",
                str(key),
                factor=_factor_identity(line.get("factor") or line.get("factor_id") or line.get("cause_id") or line.get("cause_factor_id") or edge.get("factor") or edge.get("cause_id")),
                mechanism=optional_text(line.get("mechanism") or line.get("economic_mechanism") or edge.get("mechanism")),
                segment_ids=_segment_ids(line.get("segment_ids") or line.get("segment") or line.get("segment_id") or edge.get("segment_ids")),
                financial_line=financial_line,
                metric_class=metric_class,
                accounting_basis=_basis_label(line.get("accounting_basis") or line.get("tax_basis") or tax_basis(financial_line)),
                timing=_timing(line, edge),
                evidence_ids=sorted({str(item) for item in evidence if item}),
                delta=float(delta or 0.0),
                delta_unit="schedule_native_value",
                overlap_group=optional_text(line.get("overlap_group") or edge.get("overlap_group")),
                estimation_method=optional_text(line.get("estimation_method") or edge.get("estimation_method")),
            )
        )
    return channels


def _compare_identity(overlay_value: str | None, dependency_value: str | None) -> str:
    if not overlay_value or not dependency_value:
        return "unknown"
    return "match" if _name_key(overlay_value) == _name_key(dependency_value) else "different"


def _compare_segments(overlay_segments: list[str], dependency_segments: list[str]) -> str:
    if not overlay_segments or not dependency_segments:
        return "unknown"
    overlay_set = set(overlay_segments)
    dependency_set = set(dependency_segments)
    if overlay_set == dependency_set:
        return "match"
    return "different" if overlay_set.isdisjoint(dependency_set) else "unknown"


def _compare_basis(overlay_channel: dict, dependency_channel: dict) -> str:
    overlay_basis = overlay_channel.get("accounting_basis")
    if not overlay_basis:
        return "unknown"
    dependency_basis = dependency_channel.get("accounting_basis")
    # An explicit accounting-layer label (e.g. "ebit") is compatible with the same statement line.
    if _name_key(overlay_basis) == _name_key(dependency_channel.get("financial_line")):
        return "match"
    if not dependency_basis:
        return "unknown"
    return "match" if _name_key(overlay_basis) == _name_key(dependency_basis) else "different"


def _compare_timing(overlay_channel: dict, dependency_channel: dict) -> str:
    overlay_timing = overlay_channel["timing"]
    dependency_timing = dependency_channel["timing"]
    statuses = []
    for field in ("lag", "duration"):
        overlay_value = overlay_timing[field]
        dependency_value = dependency_timing[field]
        if overlay_value is None or dependency_value is None:
            statuses.append("unknown")
        elif float(overlay_value) == float(dependency_value):
            statuses.append("match")
        elif overlay_timing[f"{field}_unit"] == dependency_timing[f"{field}_unit"]:
            statuses.append("different")
        else:
            statuses.append("unknown")
    fade_overlay = overlay_timing["fade_years"]
    fade_dependency = dependency_timing["fade_years"]
    if fade_overlay is not None and fade_dependency is not None and float(fade_overlay) != float(fade_dependency):
        statuses.append("different")
    if "different" in statuses:
        return "different"
    return "unknown" if "unknown" in statuses else "match"


def _channel_relation(overlay_channel: dict, dependency_channel: dict) -> tuple[str, str]:
    """Classify a channel pair as the same identity, independent, or unresolved."""
    same_line = _name_key(overlay_channel["financial_line"]) == _name_key(dependency_channel["financial_line"])
    factor = _compare_identity(overlay_channel["factor"], dependency_channel["factor"])
    mechanism = _compare_identity(overlay_channel["mechanism"], dependency_channel["mechanism"])
    segment = _compare_segments(overlay_channel["segment_ids"], dependency_channel["segment_ids"])
    if factor == "different":
        return "independent", "distinct_factor"
    if mechanism == "different":
        return "independent", "distinct_mechanism_same_line" if same_line else "distinct_line_different_mechanism"
    if segment == "different":
        return "independent", "distinct_segment"
    basis = _compare_basis(overlay_channel, dependency_channel)
    timing = _compare_timing(overlay_channel, dependency_channel)
    if factor == mechanism == segment == "match":
        if basis == "different":
            return "independent", "incompatible_accounting_basis"
        if timing == "different":
            return "independent", "incompatible_timing"
        if basis == "match" and timing == "match":
            return "same", "identical_economic_identity"
        return "unresolved", "insufficient_timing_or_accounting_basis"
    return "unresolved", "insufficient_identity"


def _channel_ref(channel: dict) -> dict:
    return {
        "channel_id": channel["channel_id"],
        "source": channel["source"],
        "label": channel["label"],
        "factor": channel["factor"],
        "mechanism": channel["mechanism"],
        "segment_ids": channel["segment_ids"],
        "financial_line": channel["financial_line"],
        "accounting_basis": channel["accounting_basis"],
    }


def _identity_summary(overlay_channel: dict, dependency_channels: list[dict]) -> dict:
    return {
        "factor": overlay_channel["factor"],
        "mechanism": overlay_channel["mechanism"],
        "segment_ids": overlay_channel["segment_ids"],
        "financial_lines": sorted({str(overlay_channel["financial_line"]), *[str(channel["financial_line"]) for channel in dependency_channels]}),
        "timing": {"overlay": overlay_channel["timing"], "dependency": dependency_channels[0]["timing"]},
        "accounting_basis": overlay_channel["accounting_basis"],
    }


def _unresolved_delta(overlay_delta: float, dependency_delta: float) -> tuple[dict, dict]:
    independent = {
        "overlay": float(overlay_delta),
        "dependency": float(dependency_delta),
        "overlay_unit": "overlay_native_shift",
        "dependency_unit": "schedule_native_value",
        "note": "Independent case applies both channels in their own layers; the units are not directly additive.",
    }
    deduplicated = {
        "overlay": 0.0,
        "dependency": float(dependency_delta),
        "overlay_unit": "overlay_native_shift",
        "dependency_unit": "schedule_native_value",
    }
    return independent, deduplicated


def reconcile_overlay_against_schedule(overlay: dict, schedule: dict | None) -> tuple[dict, dict]:
    """Canonical-factor reconciliation of a generic macro overlay against a dependency schedule.

    Financial-line equality is not economic identity: membership growth, pricing, advertising and FX can
    independently move the same ``revenue`` line, while one pricing mechanism can transmit through both
    revenue and COGS/EBIT. Each overlay and dependency transmission is therefore represented as a channel
    identified by (canonical factor, mechanism, affected exposure/segment, financial line, timing,
    accounting/tax basis). Overlap is de-duplicated only when those identities coincide; a channel with the
    same line but a different mechanism is preserved. When attributes are insufficient to either prove
    coincidence or prove independence, the overlap is reported as unresolved, the conservative treatment is
    a suppressed labeled-overlay channel, and both the independent and deduplicated deltas are disclosed so
    downstream scenario logic can widen its range instead of claiming proven double-count elimination.

    The researched dependency schedule channel wins over the labeled macro assumption whenever identities
    genuinely coincide. Returns ``(reconciled_overlay, meta)``; the legacy meta keys are retained for
    callers such as ``engine.py``.
    """
    overlay = overlay or {}
    schedule = schedule or {}
    dep_lines = []
    for line_key, line_val in (schedule.get("lines") or {}).items():
        if isinstance(line_val, dict) and _line_has_magnitude(line_val):
            dep_lines.append(str(line_key).lower())
    overlay_channels = _overlay_channels(overlay)
    dependency_channels = _dependency_channels(schedule)
    suppressed_keys: set[str] = set()
    overlaps_resolved = []
    unresolved_overlaps = []
    independent_preserved = []
    for overlay_channel in overlay_channels:
        if not overlay_channel["keys"]:
            continue
        # Coarse macro channels compete only on their own statement area; explicit structural channels
        # carry enough identity to be compared across lines (the same mechanism can hit revenue and EBIT).
        compare_across_lines = overlay_channel["factor_specific"] or overlay_channel["mechanism_specific"]
        candidates = [
            (dependency_channel, *_channel_relation(overlay_channel, dependency_channel))
            for dependency_channel in dependency_channels
            if compare_across_lines or overlay_channel["line_family"] == dependency_channel["line_family"]
        ]
        if not candidates:
            continue
        duplicates = [channel for channel, relation, _reason in candidates if relation == "same"]
        if duplicates:
            suppressed_keys.update(overlay_channel["keys"])
            overlaps_resolved.append(
                {
                    "channels": [_channel_ref(overlay_channel), *[_channel_ref(channel) for channel in duplicates]],
                    "action": "suppressed_overlay_channel",
                    "identity": _identity_summary(overlay_channel, duplicates),
                    "reason": "same canonical factor, transmission mechanism, exposure, timing and accounting/tax basis; researched dependency channel preferred over the labeled macro assumption",
                }
            )
            continue
        unresolved = [(channel, reason) for channel, relation, reason in candidates if relation == "unresolved"]
        if unresolved:
            suppressed_keys.update(overlay_channel["keys"])
            for dependency_channel, reason in unresolved:
                delta_independent, delta_deduplicated = _unresolved_delta(overlay_channel["delta"], dependency_channel["delta"])
                unresolved_overlaps.append(
                    {
                        "overlay_channel": _channel_ref(overlay_channel),
                        "dependency_channel": _channel_ref(dependency_channel),
                        "reason": reason,
                        "alternative_treatment": "independent_vs_deduplicated",
                        "delta_independent": delta_independent,
                        "delta_deduplicated": delta_deduplicated,
                        "conservative_treatment": "suppressed_overlay_channel",
                    }
                )
            continue
        for dependency_channel, _relation, reason in candidates:
            independent_preserved.append({"channels": [_channel_ref(overlay_channel), _channel_ref(dependency_channel)], "reason": reason})
    reconciled = {key: value for key, value in overlay.items() if key != "channels"}
    for key in suppressed_keys:
        reconciled.pop(key, None)
    overlay_revenue_overlap = bool(set(_MACRO_REVENUE_KEYS) & suppressed_keys)
    overlay_margin_overlap = bool(set(_MACRO_MARGIN_KEYS) & suppressed_keys)
    if unresolved_overlaps:
        double_count_status = "unresolved"
    elif overlaps_resolved:
        double_count_status = "resolved"
    else:
        double_count_status = "no_overlap"
    resolution_parts = []
    if overlaps_resolved:
        resolution_parts.append(f"{len(overlaps_resolved)} proven duplicate economic channel(s): researched dependency authoritative, overlapping overlay channel suppressed")
    if unresolved_overlaps:
        resolution_parts.append(
            f"{len(unresolved_overlaps)} unresolved overlap(s): insufficient channel identity; conservative deduplicated treatment applied with independent and deduplicated deltas disclosed"
        )
    if independent_preserved:
        resolution_parts.append(f"{len(independent_preserved)} independent economic mechanism(s) preserved")
    if not resolution_parts:
        resolution_parts.append("independent mechanisms: overlay and dependency affect disjoint economic channels or lines; both retained")
    meta = {
        "channels_overlay": overlay_channels,
        "channels_dependency": dependency_channels,
        "overlaps_resolved": overlaps_resolved,
        "independent_preserved": independent_preserved,
        "unresolved_overlaps": unresolved_overlaps,
        "double_count_status": double_count_status,
        "dependency_material": bool(dep_lines),
        # Legacy keys kept for engine.py and existing consumers.
        "overlay_revenue_overlap": overlay_revenue_overlap,
        "overlay_margin_overlap": overlay_margin_overlap,
        "dependency_lines": dep_lines,
        "overlap_resolution": "; ".join(resolution_parts),
        "overlay_channels_retained": sorted(reconciled),
    }
    return reconciled, meta


def _with_scenario_assumption_overrides(assumptions_rows: list[dict], scenario: dict, scenario_id: str, horizon: int) -> tuple[list[dict], list[dict]]:
    """Apply explicit company-specific scenario assumption paths without altering base assumptions.

    ``scenario["assumption_overrides"]`` maps a named assumption metric to either a full forecast
    path or ``{"values": [...]}`` / ``{"shift": [...]}``. Missing/unusable overrides are ignored and
    recorded as refusals rather than invented. The resulting rows carry scenario provenance, low
    confidence, and the scenario's evidence ids so they are distinguishable from base or macro cases.
    """
    overrides = scenario.get("assumption_overrides") or {}
    if not isinstance(overrides, dict) or not overrides:
        return assumptions_rows, []
    rows = copy.deepcopy(assumptions_rows)
    by_metric = {row.get("metric"): row for row in rows if isinstance(row, dict)}
    applied: list[dict] = []
    description = str(scenario.get("description") or scenario.get("label") or scenario_id)
    bounds = {
        "revenue_growth": (-0.95, 1.0),
        "ebit_margin": (0.001, 0.95),
        "gross_margin": (0.001, 0.99),
        "operating_margin": (0.001, 0.95),
        "capex_pct_revenue": (0.0, 0.75),
        "nwc_pct_incremental_revenue": (-0.5, 1.0),
        "cash_tax_rate": (0.0, 0.6),
        "dep_amort_pct_revenue": (0.0, 0.75),
        "sbc_pct_revenue": (0.0, 0.5),
        "share_dilution_pct": (-0.2, 0.25),
    }
    for metric, spec in overrides.items():
        row = by_metric.get(metric)
        if row is None:
            continue
        base_values = [float(v) for v in (row.get("values") or [])]
        if not base_values:
            continue
        if isinstance(spec, dict):
            if spec.get("values") is not None:
                raw_values = [float(v) for v in spec.get("values") or []]
                spec_basis = spec.get("basis")
            elif spec.get("shift") is not None:
                shifts = [float(v) for v in spec.get("shift") or []]
                raw_values = [base_values[index] + (shifts[index] if index < len(shifts) else shifts[-1] if shifts else 0.0) for index in range(len(base_values))]
                spec_basis = spec.get("basis")
            else:
                continue
        elif isinstance(spec, (list, tuple)):
            raw_values = [float(v) for v in spec]
            spec_basis = None
        else:
            continue
        if not raw_values:
            continue
        if len(raw_values) < horizon:
            raw_values = list(raw_values) + [raw_values[-1]] * (horizon - len(raw_values))
        raw_values = raw_values[:horizon]
        if metric in bounds:
            low, high = bounds[metric]
            raw_values = [min(high, max(low, value)) for value in raw_values]
        row["values"] = raw_values
        row["provenance"] = "scenario_assumption"
        row["rationale"] = f"{description} Explicit company-specific scenario path; not a probability-weighted forecast."
        # Scenario assumptions are explicit stresses, not evidence-grounded base observations; keep
        # their evidence provenance on the scenario record instead of injecting ids validation could
        # reject or misread as management guidance.
        row["evidence_ids"] = []
        row["assumption_id"] = f"scenario_{scenario_id}_{metric}"
        row["confidence"] = "low"
        uncertainty = {"basis": "explicit company-specific scenario assumption"}
        if spec_basis:
            uncertainty["stress_assumption_basis"] = spec_basis
        row["uncertainty"] = uncertainty
        row["scenario"] = scenario_id
        applied.append({
            "metric": metric,
            "scenario_id": scenario_id,
            "base_values": base_values[:horizon],
            "new_values": raw_values,
            "basis": spec_basis or "explicit_path",
        })
    return rows, applied


def _with_generic_overlay(assumptions_rows: list[dict], overlay: dict, scenario_id: str, description: str, horizon: int) -> tuple[list[dict], list[dict]]:
    """Apply an explicit generic macro overlay to forecast assumptions and return applied overrides."""
    if not overlay:
        return assumptions_rows, []
    rows = copy.deepcopy(assumptions_rows)
    applied = []
    by_metric = {row["metric"]: row for row in rows}
    for metric, key_y1, key_y2 in (("revenue_growth", "revenue_growth_shift_y1", "revenue_growth_shift_y2"), ("ebit_margin", "margin_shift_y1", "margin_shift_y2")):
        if key_y1 not in overlay and key_y2 not in overlay:
            continue
        row = by_metric.get(metric)
        if not row:
            continue
        new_values = list(row["values"])
        if key_y1 in overlay:
            new_values[0] += float(overlay[key_y1])
        if key_y2 in overlay and len(new_values) > 1:
            new_values[1] += float(overlay[key_y2])
        row["values"] = new_values[:horizon]
        row["provenance"] = "scenario_assumption"
        row["rationale"] = f"{description} Explicit scenario overlay applied to base path; not a probability-weighted forecast."
        row["evidence_ids"] = []
        row["assumption_id"] = f"scenario_{scenario_id}_{metric}"
        row["confidence"] = "low"
        row["uncertainty"] = {"basis": "explicit scenario assumption overlay"}
        row["scenario"] = scenario_id
        applied.append({"metric": metric, "scenario_id": scenario_id, "overlay": {key_y1: overlay.get(key_y1), key_y2: overlay.get(key_y2)}, "new_values": row["values"]})
    return rows, applied


def claims_with_modeled_dilution(claims: dict, forecast: dict) -> dict:
    """Apply denominator dilution only when explicit SBC addback + share roll-forward policy is active."""
    treatment = (forecast or {}).get("sbc_treatment") or {}
    if not treatment.get("sbc_added_back_to_fcff"):
        return claims
    factor = 1.0
    for row in (forecast or {}).get("rows", []):
        factor *= 1.0 + float(row.get("share_dilution_pct", 0.0) or 0.0)
    if factor <= 1.0:
        return claims
    adjusted = dict(claims)
    adjusted["diluted_shares"] = float(claims["diluted_shares"]) * factor
    adjusted["dilution_share_factor"] = factor
    adjusted["dilution_note"] = "SBC added back to FCFF and terminal/equity value divided by cumulative modeled share count growth."
    return adjusted


def peer_method_for_company(  # pylint: disable=too-many-arguments
    profile: dict,
    forecast: dict,
    cost_cap: dict,
    peer_metrics: dict,
) -> dict | None:
    """Build a peer relative valuation and refuse consensus multiples below three credible peers."""
    available = peer_metrics.get("metrics", {})
    peer_tickers = [item["peer"] for item in (cost_cap.get("bottom_up_beta") or {}).get("peers", [])]
    if not peer_tickers:
        # Discovery may select credible peers even when peer beta acquisition is unavailable;
        # peer relative valuation still uses the independently discovered peer set.
        peer_tickers = list(available.keys())
    peers = []
    excluded = []
    for ticker in peer_tickers:
        record = available.get(ticker)
        if not record or record.get("evToEBITDA") is None:
            excluded.append({"peer": ticker, "reason": "peer EV/EBITDA metric not acquired"})
            continue
        multiple = float(record["evToEBITDA"])
        if multiple <= 0 or multiple > 60:
            excluded.append({"peer": ticker, "reason": f"invalid or outlier EV/EBITDA multiple {multiple:.2f}"})
            continue
        peers.append({"name": ticker, "multiple": multiple, "source": record.get("source_url", "FMP key metrics"), "quality": "provider_secondary"})
    if not peers:
        return None
    first_year = forecast["rows"][0]
    forward_ebitda = float(first_year["ebit"]) + float(first_year["depreciation_amortization"])
    if forward_ebitda <= 0:
        return None
    result = peer_valuation(
        metric_name="forward_year1_ev_ebitda",
        subject_metric_value=forward_ebitda,
        peers=peers,
        shares_or_units=profile["shares"],
        currency=profile["valuation_currency"],
        require_peers=3,
    )
    warnings = result["warnings"] + [f"excluded_peer:{item['peer']}:{item['reason']}" for item in excluded]
    base = {
        "template_id": "peer_valuation",
        "template_version": "1.0.0",
        "status": "production",
        "currency": profile["valuation_currency"],
        "unit": profile["unit"],
        "calculations": {"peer_valuation": result, "excluded_peers": excluded, "forward_ebitda": forward_ebitda, "credible_peer_count": len(peers)},
        "warnings": warnings,
        "evidence_ids": [f"PEER_MULTIPLE_{peer['name']}" for peer in peers],
        "confidence": "low",
        "limitations": result["limitations"],
    }
    if len(peers) < 3:
        return {
            **base,
            "applicable": False,
            "outputs": {},
            "refusal_reasons": [f"fewer_than_3_credible_peers:{len(peers)}; per-peer comparisons shown but no consensus multiple valuation accepted"],
            "warnings": [*warnings, "peer_valuation_refused_fewer_than_3_credible_peers"],
        }
    median_ev = result["implied_value_median"]
    low_ev, high_ev = result["implied_value_range"]
    return {
        **base,
        "applicable": True,
        "outputs": {
            "enterprise_value": median_ev,
            "enterprise_value_range": [low_ev, high_ev],
            "equity_value": _ps_from_ev(median_ev, profile["claims"]) * profile["shares"],
            "value_per_share": _ps_from_ev(median_ev, profile["claims"]),
            "value_per_share_range": [_ps_from_ev(low_ev, profile["claims"]), _ps_from_ev(high_ev, profile["claims"])],
        },
        "confidence": "medium",
    }


def consistency_checks_for_forecast(  # pylint: disable=too-many-arguments
    profile: dict,
    forecast: dict,
    base_assumptions: dict,
    cost_cap: dict,
    assumptions_fixture: dict,
    *,
    cash_tax_rate: float = 0.21,
    nominal_growth_ceiling: float = 0.055,
) -> list[dict]:
    """Run deterministic forecast, claim, SBC and terminal consistency checks."""
    rows = forecast["rows"]
    actuals = profile["actuals"]
    terminal_growth = float(assumptions_fixture.get("terminal_growth", assumptions_fixture.get("terminal_growth", 0.03)))
    terminal_roi = float(assumptions_fixture.get("terminal_roi", 0.15))
    terminal_margin = assumptions_fixture.get("terminal_margin")
    historical_margin = (float(actuals.get("operating_income", 0.0)) / float(actuals.get("revenue", 1.0))) if actuals.get("revenue") else None
    historical_margins = [historical_margin] if historical_margin is not None else None
    checks = []
    checks.extend(check_revenue_growth_vs_capacity([float(row.get("revenue_growth", 0.0)) for row in rows]))
    checks.extend(check_margin_conditions([float(row.get("ebit_margin", 0.0)) for row in rows], historical_margins=historical_margins, rationale_provided=True))
    checks.extend(check_reinvestment_and_roic(rows, terminal_growth=terminal_growth, terminal_roic=terminal_roi, incremental_roic=terminal_roi))
    checks.extend(check_depreciation_capex(rows))
    nwc_pct = (base_assumptions.get("nwc_pct_incremental_revenue") or [None])[0]
    if nwc_pct is not None:
        checks.extend(check_working_capital(rows, nwc_pct_incremental_revenue=float(nwc_pct)))
    checks.extend(check_cash_taxes(rows, statutory_tax_rate=float(base_assumptions.get("cash_tax_rate", [cash_tax_rate])[0])))
    sbc_added_back = bool(forecast.get("sbc_treatment", {}).get("sbc_added_back_to_fcff"))
    if sbc_added_back:
        dilution_path = [profile["shares"]]
        for row in rows:
            dilution_path.append(dilution_path[-1] * (1.0 + float(row.get("share_dilution_pct", 0.0))))
        dilution_path = dilution_path[1:]
    else:
        # SBC is expensed and share issuance/repurchase financing is not modeled; hold the
        # observed share count constant for consistency with that policy.
        dilution_path = [profile["shares"]] * len(rows)
    checks.extend(
        check_sbc_dilution(
            sbc_amount=float(rows[0].get("sbc", 0.0)),
            diluted_shares_path=dilution_path,
            starting_diluted_shares=profile["shares"],
            sbc_added_back_to_fcff=sbc_added_back,
        )
    )
    if actuals.get("dividends_paid") is not None or actuals.get("buybacks") is not None:
        checks.extend(
            check_buybacks_financing(
                beginning_cash=float(actuals.get("cash_and_investments", actuals.get("cash_and_equivalents", 0.0))),
                operating_cash_flow=float(actuals.get("operating_cash_flow", 0.0)),
                capex=float(actuals.get("capex", 0.0)),
                dividends=float(actuals.get("dividends_paid", 0.0) or 0.0),
                buybacks=float(actuals.get("buybacks", 0.0) or 0.0),
                debt_issuance=0.0,
                debt_repayment=0.0,
                ending_cash_reported_or_forecast=float(actuals.get("cash_and_investments", actuals.get("cash_and_equivalents", 0.0))),
            )
        )
    checks.extend(
        check_terminal_assumptions(
            wacc=cost_cap["wacc"],
            terminal_growth=terminal_growth,
            terminal_roic=terminal_roi,
            terminal_margin=float(terminal_margin) if terminal_margin is not None else None,
            historical_margins=historical_margins,
            nominal_growth_ceiling=nominal_growth_ceiling,
        )
    )
    checks.extend(check_currency_inflation(cashflow_currency=profile["valuation_currency"], discount_currency=cost_cap["currency"], nominally_consistent=True))
    return checks


def assumption_map_first_tax(assumptions: list[dict], *, cash_tax_rate: float = 0.21) -> float:
    """Return the first forecast-year cash tax rate, defaulting to 21% if absent."""
    for row in assumptions:
        if row.get("metric") == "cash_tax_rate":
            return float(row["values"][0]) if row.get("values") else cash_tax_rate
    return cash_tax_rate


def normalized_terminal_fcff(rows: list[dict], growth: float, *, terminal_margin: float | None, terminal_roi: float, tax_rate: float) -> float | None:
    """Normalized terminal FCFF from mature margin/ROIC so elevated explicit-period capex does not depress terminal value."""
    if not rows or terminal_roi <= 0 or growth >= terminal_roi:
        return None
    last = rows[-1]
    revenue = float(last.get("adjusted_revenue", last.get("revenue", 0.0)))
    margin = float(terminal_margin) if terminal_margin is not None else float(last.get("ebit_margin", 0.0))
    if revenue <= 0 or margin <= 0:
        return None
    tax = float(last.get("cash_tax_rate", tax_rate))
    # Year-N normalized FCFF: DCF applies the single (1+g) growth step in the Gordon terminal value.
    terminal_nopat = revenue * margin * (1.0 - tax)
    reinvestment_rate = growth / terminal_roi
    value = terminal_nopat * (1.0 - reinvestment_rate)
    return value if value > 0 else None


# Normalized terminal cash flow uses mature margin/ROIC; pass explicitly to DCF calls.


def build_base_assumptions(
    fallback: dict,
    snapshot_response: dict | None,
    *,
    horizon: int,
    evidence_by_id: dict[str, dict],
    profile: dict | None = None,
) -> tuple[list[dict], dict]:
    """Overlay validated AI assumptions on deterministic fallback anchors and apply accounting corrections."""
    rows: dict[str, dict] = {}
    for metric, values in fallback["assumptions"].items():
        if metric not in OPERATING_FORECAST_METRICS:
            continue
        path = [float(v) for v in (values if isinstance(values, list) else [values])]
        if len(path) == 1:
            path = path * horizon
        rows[metric] = {
            "assumption_id": f"fallback_{metric}",
            "metric": metric,
            "values": path[:horizon],
            "unit": "fraction",
            "provenance": "derived_calculation" if metric in ("cash_tax_rate", "dep_amort_pct_revenue", "capex_pct_revenue", "sbc_pct_revenue") else "independent_forecast",
            "evidence_ids": [],
            "rationale": "Deterministic fallback anchored to latest reported actuals; overridden by validated AI assumption when available.",
            "confidence": "low",
            "uncertainty": {"basis": "fallback assumption"},
        }
    ai_validation = {"accepted": [], "rejected": [], "warnings": [], "missing_information": [], "scenario_differences": {}, "forecasting_requirements": []}
    if snapshot_response:
        payload = snapshot_response.get("payload", {})
        validation = validate_ai_forecast_proposal(payload, horizon=horizon, evidence_by_id=evidence_by_id)
        ai_validation = {
            "accepted": validation["accepted"],
            "rejected": validation["rejected"],
            "warnings": validation["warnings"],
            "missing_information": validation["missing_information"],
            "scenario_differences": validation["scenario_differences"],
            "forecasting_requirements": validation["requirements"],
            "provenance_counts": validation["provenance_counts"],
        }
        for assumption in validation["accepted"]:
            if assumption["metric"] in rows:
                rows[assumption["metric"]] = assumption
    ordered = [rows[metric] for metric in sorted(rows)]
    corrections = []
    if profile is not None and rows:
        ordered, corrections = apply_capex_accounting_correction(ordered, profile, horizon)
        if corrections:
            ai_validation["accounting_corrections"] = corrections
            ai_validation["warnings"] = list(ai_validation.get("warnings", [])) + [f"capex_accounting_correction:scaled_tangible_basis_by_{item['scale']:.3f}x" for item in corrections]
    return ordered, ai_validation


def build_frozen_valuation_payload(profile: dict, valuation: dict, as_of, *, include_refused_methods: bool = True, withhold_reasons: list[str] | None = None) -> dict:
    """Freeze only values allowed into the independent analyst comparison."""
    methods = valuation.get("methods", []) if include_refused_methods else [m for m in valuation.get("methods", []) if m.get("applicable", True)]
    reasons = list(withhold_reasons or [])
    if valuation.get("domain_signoff_outstanding") and "domain_signoff_outstanding" not in reasons:
        reasons.append("domain_signoff_outstanding")
    payload = {
        "company_id": profile.get("company_id"),
        "ticker": profile["ticker"],
        "company": profile["name"],
        "valuation_currency": profile["valuation_currency"],
        "base_value_per_share": None if reasons else valuation.get("base_value_per_share"),
        "base_equity_value": None if reasons else valuation.get("base_equity_value"),
        "market_price": profile["price"],
        "base_upside_downside_pct": None if reasons else valuation.get("base_upside_downside_pct"),
        "scenario_values": {} if reasons else {sid: row.get("value_per_share") for sid, row in valuation.get("scenarios", {}).items() if row.get("value_per_share") is not None},
        "method_values": [] if reasons else [{"template_id": method["template_id"], "value_per_share": (method.get("outputs") or {}).get("value_per_share")} for method in methods],
        "as_of": iso_utc(as_of),
    }
    if reasons:
        payload.update({"authoritative": False, "withhold_reasons": reasons})
    return payload
