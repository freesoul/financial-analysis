"""Deterministic revaluation from an already-acquired company analysis.

This is the production implementation shared by replay tooling and evidence recovery. It
performs no acquisition and no AI calls; it re-runs the valuation engine with existing
profile, assumptions, cost of capital and evidence.
"""

from __future__ import annotations

import copy


class RevaluationError(ValueError):
    """Raised when an analysis lacks the frozen inputs required for safe revaluation."""


def recompute_analysis_valuation(result: dict, *, assumption_overrides: dict[str, list[float]] | None = None) -> dict:
    """Re-run the valuation engine for one analysis with optional assumption overrides."""
    if not isinstance(result, dict):
        raise RevaluationError("analysis result must be a mapping")
    from ..analysis.orchestrator import _peer_metrics_for_engine, _scenario_schedule_provider  # pylint: disable=import-outside-toplevel
    from ..cases.stock_valuation import GENERIC_SCENARIOS  # pylint: disable=import-outside-toplevel
    from .engine import value_company  # pylint: disable=import-outside-toplevel

    before = (result.get("valuation") or {}).get("base_value_per_share")
    frozen_valuation = result.get("valuation") or {}
    forecast = result.get("forecast") or {}
    profile = copy.deepcopy(result.get("profile") or {})
    cost_cap = copy.deepcopy(result.get("cost_of_capital"))
    if cost_cap is None:
        raise RevaluationError("analysis has no cost_of_capital; cannot revalue")
    if not isinstance(profile, dict) or not profile:
        raise RevaluationError("analysis has no profile; cannot revalue")
    base_assumptions = copy.deepcopy(frozen_valuation.get("assumptions") or forecast.get("assumptions") or [])
    assumptions_fixture = copy.deepcopy(forecast.get("assumptions_fixture") or {"assumptions": {}})
    ai_validation = copy.deepcopy(frozen_valuation.get("ai_validation") or forecast.get("ai_validation") or {})
    evidence_by_id = {entry["evidence_id"]: entry for entry in (result.get("evidence") or []) if isinstance(entry, dict) and entry.get("evidence_id")}
    peers = result.get("peers") or {}
    dependencies = result.get("dependencies") or {}
    horizon_years = result.get("horizon_years")
    if horizon_years:
        horizon = int(horizon_years)
    elif base_assumptions:
        horizon = len(base_assumptions[0].get("values") or []) or 5
    else:
        horizon = 5

    applied: dict[str, list[float]] = {}
    for assumption in base_assumptions:
        metric = assumption.get("metric")
        if assumption_overrides and metric in assumption_overrides:
            replacement = list(assumption_overrides[metric])
            length = len(assumption.get("values") or []) or horizon
            if not replacement:
                raise RevaluationError(f"empty override for metric {metric!r}")
            if len(replacement) < length:
                replacement = replacement + [replacement[-1]] * (length - len(replacement))
            assumption["values"] = replacement[:length]
            applied[metric] = assumption["values"]

    provider = _scenario_schedule_provider(profile, dependencies)
    valuation = value_company(
        profile,
        cost_cap,
        base_assumptions=base_assumptions,
        assumptions_fixture=assumptions_fixture,
        valuation_assumptions_all={"scenarios": GENERIC_SCENARIOS},
        evidence_by_id=evidence_by_id,
        peer_metrics=_peer_metrics_for_engine(peers),
        ai_validation=ai_validation,
        horizon=horizon,
        dependency_schedule_provider=provider,
    )
    return {
        "ticker": result.get("ticker"),
        "base_value_per_share_before": before,
        "base_value_per_share_after": valuation.get("base_value_per_share"),
        "overrides": applied,
        "valuation": valuation,
    }


__all__ = ["RevaluationError", "recompute_analysis_valuation"]
