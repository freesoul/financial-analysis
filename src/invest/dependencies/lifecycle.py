"""Per-edge dependency lifecycle classification and blocked-reason reporting (WP-C1).

A quantified edge is not evidence of transmission.  This module classifies,
for every discovered/validated edge, how far it actually travelled:
discovered -> validated -> quantified -> compiled -> scenario-activated ->
affecting financial statements -> affecting valuation, and assigns a
machine-readable ``blocked_reason`` (with detail and next evidence needed)
to inactive edges instead of silently reporting a zero contribution.
Activation is never faked: ``affects_valuation`` here means a non-zero
dependency-schedule candidate at the dependency stage; the orchestrator's
valuation audit remains authoritative for the final flag.
"""

from __future__ import annotations

# Machine-readable inactive reasons.  The first block is the WP-C1 contract;
# the remaining codes distinguish supersession and schedule dedupe honestly.
BLOCKED_REASONS = {
    "no_scenario_path_for_cause",
    "canonical_id_mismatch",
    "zero_shock_delta",
    "qualitative_no_coefficient",
    "direction_unknown",
    "pruned_below_materiality",
    "no_financial_line",
    "schedule_zero",
    "provider_scenario_unmapped",
    "suppressed_by_overlay_reconciliation",
    "superseded_by_quantitative_refinement",
    "identity_propagation_double_count_excluded",
    "unit_mismatch",
    "validated_not_compiled",
}

_NEXT_EVIDENCE = {
    "no_scenario_path_for_cause": (
        "add an explicit shared-scenario factor path (with evidence) for this cause, "
        "or keep it as an isolated reference-move sensitivity only"
    ),
    "canonical_id_mismatch": (
        "align the scenario/provider factor identity with the registered canonical factor "
        "(basis/unit/concept) through the explicit alias mechanism, or register the distinct concept separately"
    ),
    "zero_shock_delta": (
        "supply a non-zero scenario path for this cause in at least one shared scenario, "
        "or widen the edge lag/duration window if the shock timing was missed"
    ),
    "qualitative_no_coefficient": (
        "obtain a disclosed, derived or empirical coefficient (method A-D) "
        "or an explicitly labelled method-E assumption range"
    ),
    "direction_unknown": "resolve the transmission direction from mechanism/evidence; no numerical sign may be inferred while direction is unknown",
    "pruned_below_materiality": (
        "provide evidence of larger exposure/share so the aggregated impact clears the materiality threshold, "
        "or retain as immaterial disclosure only"
    ),
    "no_financial_line": "map the effect node to a financial-statement line that the forecast/FCFF schedule consumes",
    "schedule_zero": (
        "check the dependency schedule line for this edge's financial line: "
        "the simulated delta did not produce a non-zero schedule value"
    ),
    "provider_scenario_unmapped": (
        "map the activated shared scenario into the valuation provider scenarios "
        "(bear/bull/base or named scenario) so its schedule is actually applied"
    ),
    "suppressed_by_overlay_reconciliation": (
        "the researched schedule was suppressed in favour of the generic overlay for this channel; "
        "reconcile channel identities (factor/mechanism/segment/basis/timing) before applying both"
    ),
    "superseded_by_quantitative_refinement": (
        "no further evidence needed for calculation: a higher-specificity quantitative estimate "
        "supersedes this route; keep for provenance only"
    ),
    "identity_propagation_double_count_excluded": (
        "no further evidence needed: the upstream originating-cause edge already carries this effect "
        "into the forecast; the identity edge is excluded from the FCFF schedule to avoid double counting"
    ),
    "unit_mismatch": "correct the factor/effect units so the edge validates against the registered factor and node units",
    "validated_not_compiled": "check edge status/scenario applicability and unit validation so the validated edge enters the compiled DAG",
}


def materiality_impact_pct(edge_like: dict) -> float | None:
    """Return the declared potential impact (% of operating profit) when present."""
    materiality = edge_like.get("materiality") or {}
    for key in ("potential_impact_pct_operating_profit", "potential_impact_pct"):
        value = materiality.get(key)
        if value is not None:
            try:
                return abs(float(value))
            except (TypeError, ValueError):
                return None
    return None


def is_economically_material(edge_like: dict, *, threshold_pct: float = 2.0) -> bool:
    """Whether an edge is economically material enough to require a blocked reason."""
    impact = materiality_impact_pct(edge_like)
    if impact is not None and impact >= threshold_pct:
        return True
    materiality = edge_like.get("materiality") or {}
    criticality = str(materiality.get("criticality") or "").lower()
    return criticality in {"high", "critical"}


def classify_blocked_reason(facts: dict) -> tuple[str | None, str]:
    """Classify why an edge did not affect valuation, from factual lifecycle inputs.

    ``facts`` keys (all optional with honest defaults):
    quantified, direction (int), direction_status, compiled_active,
    scenario_activated, affects_statements, affects_valuation_candidate,
    pruned, superseded_by, superseded_kind ("disclosed"|"refinement"),
    identity_excluded, schedule_line_present, schedule_line_nonzero,
    cause_in_any_scenario_path, cause_scenario_shock_nonzero,
    canonical_mismatch_candidates (list), unit_error, financial_line_mapped.
    Returns ``(blocked_reason, detail)``; reason is None only when the edge
    actually affects valuation (candidate) at this stage.
    """
    if facts.get("affects_valuation_candidate"):
        return None, "edge contributed a non-zero dependency schedule line; final affects_valuation is confirmed by the valuation audit"
    if facts.get("identity_excluded"):
        return "identity_propagation_double_count_excluded", (
            "identity/derived propagation of an upstream originating-cause delta was excluded from the FCFF schedule "
            f"(upstream line {facts.get('upstream_financial_line')!r}); the originating edge carries the effect once"
        )
    if facts.get("superseded_by"):
        if facts.get("superseded_kind") == "disclosed":
            return "suppressed_by_overlay_reconciliation", f"superseded by disclosed-sensitivity edge {facts.get('superseded_by')!r} for the same cause to prevent double counting"
        return "superseded_by_quantitative_refinement", f"superseded by quantitative refinement {facts.get('superseded_by')!r}; retained for provenance, excluded from calculation"
    direction_status = str(facts.get("direction_status") or "unknown")
    if facts.get("quantified") and (facts.get("direction") == 0 or direction_status in {"unknown", "ambiguous"}):
        return "direction_unknown", "quantified sensitivity exists but direction is unknown/ambiguous, so no signed transmission is applied"
    if not facts.get("quantified"):
        if facts.get("direction") == 0 or direction_status in {"unknown", "ambiguous"}:
            return "direction_unknown", "no coefficient and direction is unknown/ambiguous; neither magnitude nor sign may be inferred"
        return "qualitative_no_coefficient", "edge is qualitative/refused: no evidence-backed coefficient, so no numeric delta can be transmitted"
    if facts.get("unit_error"):
        return "unit_mismatch", str(facts.get("unit_error"))
    if facts.get("pruned"):
        return "pruned_below_materiality", "aggregated impact for this cause stayed below the materiality threshold in graph compilation"
    if not facts.get("financial_line_mapped", True):
        return "no_financial_line", "effect node has no mapped financial-statement line consumed by the schedule/forecast"
    if not facts.get("compiled_active"):
        return "validated_not_compiled", "edge was validated but did not enter any compiled scenario DAG (status/scenario/unit gate)"
    candidates = facts.get("canonical_mismatch_candidates") or []
    if candidates and not facts.get("scenario_activated"):
        return "canonical_id_mismatch", f"scenario factor identity differs from the registered cause only by basis/concept variant; candidates: {candidates}"
    if not facts.get("scenario_activated"):
        if facts.get("cause_scenario_shock_nonzero"):
            return (
                "zero_shock_delta",
                "a non-zero shock exists for the cause in some scenario, but none reaches this edge at its lag/duration/from its originating cause",
            )
        if facts.get("cause_in_any_scenario_path"):
            return "zero_shock_delta", "the cause appears in shared scenario paths but every path delta is zero (or relative_pct against a zero/missing baseline)"
        return "no_scenario_path_for_cause", "no shared-scenario factor path exists for this cause (or its originating cause); combined scenarios therefore never shock it"
    if not facts.get("affects_statements"):
        return (
            "schedule_zero",
            (
                "the cause was shocked and the edge compiled, but no non-zero edge contribution reached a "
                "financial-statement node (check lag/duration, hedge/pass-through protection and sensitivity)"
            ),
        )
    if not facts.get("schedule_line_present", True):
        return "no_financial_line", "statement delta exists but no corresponding line is present in the dependency schedule"
    if facts.get("schedule_line_present") and not facts.get("schedule_line_nonzero", False):
        return "schedule_zero", "statement delta exists but the dependency schedule line for this financial line is zero in every activated scenario"
    return "provider_scenario_unmapped", "edge activated and reached statements, but its scenario schedule is not mapped/applied by the valuation provider scenarios"


def blocked_detail_for(reason: str | None) -> tuple[str, str]:
    """Return (detail_suffix, next_evidence) for a blocked reason."""
    if reason is None:
        return "", ""
    return reason.replace("_", " "), _NEXT_EVIDENCE.get(reason, "collect further evidence for this dependency before quantifying it")


def lifecycle_summary(rows: list[dict]) -> dict:
    """Aggregate lifecycle rows into coverage-ready counts (existing keys unchanged by callers)."""
    by_reason: dict[str, int] = {}
    material_inactive = []
    for row in rows:
        lifecycle = row.get("lifecycle") or {}
        reason = lifecycle.get("blocked_reason")
        if reason:
            by_reason[reason] = by_reason.get(reason, 0) + 1
        if lifecycle.get("material") and not lifecycle.get("affects_valuation"):
            material_inactive.append(
                {
                    "edge_id": row.get("edge_id"),
                    "cause_id": row.get("cause_id"),
                    "financial_line": row.get("financial_line"),
                    "blocked_reason": reason,
                    "blocked_detail": lifecycle.get("blocked_detail", ""),
                    "next_evidence": lifecycle.get("next_evidence", ""),
                }
            )
    return {
        "edges_by_blocked_reason": dict(sorted(by_reason.items())),
        "material_inactive_dependencies": len(material_inactive),
        "material_inactive_blocked_edges": material_inactive,
        "scenario_activated_dependencies": sum(1 for row in rows if (row.get("lifecycle") or {}).get("scenario_activated")),
        "scenario_activated_quantitative_dependencies": sum(
            1 for row in rows if (row.get("lifecycle") or {}).get("scenario_activated") and (row.get("lifecycle") or {}).get("quantified")
        ),
    }
