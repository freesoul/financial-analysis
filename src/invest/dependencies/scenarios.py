"""Shared scenario definitions, numerical factor paths and scenario-specific relationship overrides."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import datetime

from ..errors import ValidationError
from .factors import EconomicFactorRegistry, FactorKey
from .graph import GraphCompiler, ResearchGraph
from .model import CompanyBusinessMap
from .transmission import FactorShock, simulate_shock

# Valuation provider scenarios -> shared scenario ids.  Bear/bull/base are
# the orchestrator provider names; named shared scenarios (e.g.
# SUPPLY_DISRUPTION) are evaluated and scheduled here but are not silently
# claimed as bear/bull/base transmission.
PROVIDER_SCENARIO_MAPPING = {"bear": "GLOBAL_CONTRACTION", "bull": "GLOBAL_STRONGER_GROWTH", "base": "baseline"}


def scenario_provider_mapping(scenario_ids: list[str] | None = None) -> dict:
    """Return the provider->shared scenario mapping plus coverage of available ids."""
    available = list(scenario_ids or [])
    mapped_shared = set(PROVIDER_SCENARIO_MAPPING.values())
    return {
        **PROVIDER_SCENARIO_MAPPING,
        "available_shared_scenarios": sorted(set(available)),
        "mapped_shared_scenarios": sorted(mapped_shared & set(available)) if available else sorted(mapped_shared),
        "unmapped_shared_scenarios": sorted(set(available) - mapped_shared),
        "note": "bear/bull/base map to GLOBAL_CONTRACTION/GLOBAL_STRONGER_GROWTH/baseline; other shared scenarios stay explicitly unmapped for that provider",
    }


@dataclass
class ScenarioPathResult:
    """Compiled and simulated result for one shared scenario."""

    scenario_id: str
    description: str
    basis: str
    factor_paths: list[dict]
    factor_shocks: list[FactorShock]
    compiled_summary: dict
    simulation: dict
    companies: list[str]
    overrides_applied: list[dict]
    unmapped_factors: list[dict]
    alias_resolutions: list[dict] | None = None

    def to_dict(self) -> dict:
        """Return a serializable scenario result."""
        return {
            "scenario_id": self.scenario_id,
            "description": self.description,
            "basis": self.basis,
            "factor_paths": self.factor_paths,
            "factor_shocks": [
                {
                    "factor_id": shock.factor_id,
                    "label": shock.label,
                    "path_deltas": shock.path_deltas,
                    "unit": shock.unit,
                }
                for shock in self.factor_shocks
            ],
            "compiled_summary": self.compiled_summary,
            "simulation": self.simulation,
            "companies": self.companies,
            "overrides_applied": self.overrides_applied,
            "unmapped_factors": self.unmapped_factors,
            "alias_resolutions": list(self.alias_resolutions or []),
        }


def factor_id_for_key(key: dict) -> str:
    """Return canonical factor id for a scenario factor key."""
    return FactorKey.from_dict(key).canonical_id


def build_scenario_shocks(scenario: dict, registry: EconomicFactorRegistry, horizon: int) -> tuple[list[FactorShock], list[dict], list[dict]]:
    """Convert scenario factor paths into per-period factor shocks with explicit basis/evidence."""
    shocks: list[FactorShock] = []
    path_rows: list[dict] = []
    unmapped: list[dict] = []
    for path in scenario.get("factor_paths", []):
        key = path.get("factor_key")
        factor_id = path.get("factor_id") or (factor_id_for_key(key) if isinstance(key, dict) else None)
        if not factor_id:
            unmapped.append({"reason": "missing_factor_identity", "blocked_reason": "canonical_id_mismatch", "path": path})
            continue
        requested_factor_id = factor_id
        factor_id, alias_resolution = registry.resolve_factor_id(factor_id)
        try:
            factor = registry.factor(factor_id)
        except ValidationError:
            candidates = registry.basis_variant_candidates(requested_factor_id)
            unmapped.append(
                {
                    "reason": "factor_not_registered",
                    "blocked_reason": "canonical_id_mismatch" if candidates else "no_scenario_path_for_cause",
                    "blocked_detail": (
                        f"scenario factor {requested_factor_id!r} is not registered and differs only by basis from {candidates}; "
                        "the basis variant is not an eligible level/spot alias for this concept"
                        if candidates
                        else f"scenario factor {requested_factor_id!r} is not a registered canonical factor"
                    ),
                    "next_evidence": "register the scenario factor under its canonical identity or align its basis/unit with the registered factor through the explicit alias mechanism",
                    "factor_id": requested_factor_id,
                    "candidate_factor_ids": candidates,
                    "path": path,
                }
            )
            continue
        baseline = registry.latest_value(factor_id)
        values = list(path.get("values") or [])
        if not values:
            continue
        if len(values) < horizon:
            values = values + [values[-1]] * (horizon - len(values))
        values = values[:horizon]
        mode = str(path.get("mode") or "delta").lower()
        deltas: dict[int, float] = {}
        levels: list[float | None] = []
        for period, value in enumerate(values):
            if mode == "relative_pct":
                if baseline is None:
                    raise ValidationError(f"relative_pct scenario path requires baseline for {factor_id}")
                delta = float(baseline) * float(value) / 100.0
                level = float(baseline) + delta
            elif mode == "level":
                delta = float(value) - float(baseline or 0.0)
                level = float(value)
            else:
                delta = float(value)
                level = (float(baseline) + delta) if baseline is not None else None
            deltas[period] = delta
            levels.append(level)
        if all(abs(delta) <= 1e-15 for delta in deltas.values()):
            # Record the mapped-but-zero path explicitly so lifecycle reporting
            # can distinguish zero_shock_delta from no_scenario_path_for_cause.
            path_rows.append(
                {
                    "factor_id": factor_id,
                    "factor_name": factor.name,
                    "unit": factor.unit,
                    "baseline": baseline,
                    "mode": mode,
                    "input_values": values,
                    "path_deltas": {f"Q{p + 1}": d for p, d in deltas.items()},
                    "path_levels": {f"Q{p + 1}": level for p, level in enumerate(levels)},
                    "basis": path.get("basis", scenario.get("basis", "explicit_assumption")),
                    "evidence_ids": path.get("evidence_ids", []),
                    "assumption_note": path.get("assumption_note", ""),
                    "requested_factor_id": requested_factor_id,
                    "alias_resolution": alias_resolution,
                    "zero_shock_delta": True,
                }
            )
            continue
        shocks.append(
            FactorShock(
                factor_id=factor_id,
                delta=deltas.get(0, 0.0),
                unit=factor.unit,
                label=f"{scenario['scenario_id']}:{factor.name}",
                start_period=0,
                duration_periods=horizon,
                path_deltas=deltas,
            )
        )
        path_rows.append(
            {
                "factor_id": factor_id,
                "factor_name": factor.name,
                "unit": factor.unit,
                "baseline": baseline,
                "mode": mode,
                "input_values": values,
                "path_deltas": {f"Q{p + 1}": d for p, d in deltas.items()},
                "path_levels": {f"Q{p + 1}": level for p, level in enumerate(levels)},
                "basis": path.get("basis", scenario.get("basis", "explicit_assumption")),
                "evidence_ids": path.get("evidence_ids", []),
                "assumption_note": path.get("assumption_note", ""),
                "requested_factor_id": requested_factor_id,
                "alias_resolution": alias_resolution,
            }
        )
    return shocks, path_rows, unmapped


def _apply_scenario_edge_overrides(graph: ResearchGraph, scenario_id: str, overrides: dict) -> tuple[ResearchGraph, list[dict]]:
    if not overrides:
        return graph, []
    working = copy.deepcopy(graph)
    applied = []
    for edge in working.edges:
        override = overrides.get(edge.edge_id)
        if not override:
            continue
        edge.scenario_overrides = {**(edge.scenario_overrides or {}), scenario_id: copy.deepcopy(override)}
        applied.append({"edge_id": edge.edge_id, "override_fields": sorted(override.keys()), "reason": override.get("reason", "")})
    return working, applied


def evaluate_shared_scenarios(
    *,
    scenarios: list[dict],
    graph: ResearchGraph,
    compiler: GraphCompiler,
    registry: EconomicFactorRegistry,
    companies: dict[str, CompanyBusinessMap],
    as_of: datetime,
    horizon: int = 4,
) -> dict:
    """Compile and simulate every shared scenario consistently across companies."""
    del as_of
    results: dict[str, dict] = {}
    for scenario in scenarios:
        scenario_id = str(scenario.get("scenario_id") or "").strip()
        if not scenario_id:
            raise ValidationError("scenario requires scenario_id")
        working_graph, applied_overrides = _apply_scenario_edge_overrides(graph, scenario_id, scenario.get("edge_overrides") or {})
        if scenario_id == "baseline":
            shocks = []
            path_rows = []
            unmapped = []
        else:
            shocks, path_rows, unmapped = build_scenario_shocks(scenario, registry, horizon)
        compiled = compiler.compile(working_graph, scenario=scenario_id, horizon=horizon)
        simulation = simulate_shock(compiled, registry, companies, shocks, decision_threshold_pct_operating_profit=float(scenario.get("decision_threshold_pct_operating_profit", 10.0)))
        # Include scenario override applications reported by compiler and fixture-level config.
        compiled_dict = compiled.to_dict()
        results[scenario_id] = ScenarioPathResult(
            scenario_id=scenario_id,
            description=str(scenario.get("description") or ""),
            basis=str(scenario.get("basis") or "explicit_assumption"),
            factor_paths=path_rows,
            factor_shocks=shocks,
            compiled_summary={
                "is_dag": True,
                "node_count": compiled_dict["node_count"],
                "edge_count": compiled_dict["edge_count"],
                "active_edge_ids": compiled_dict["active_edges"],
                "pruned_edges": compiled_dict["pruned_edges"],
                "duplicates_removed": compiled_dict["duplicates_removed"],
                "overlap_resolutions": compiled_dict["overlap_resolutions"],
                "unit_errors": compiled_dict["unit_errors"],
                "scenario_overrides_applied": compiled.scenario_overrides_applied,
                "scenario_definition_overrides": applied_overrides,
                "identity_propagation_edge_ids": compiled_dict.get("identity_propagation_edge_ids", []),
            },
            simulation=simulation,
            companies=sorted(companies),
            overrides_applied=compiled.scenario_overrides_applied + applied_overrides,
            unmapped_factors=unmapped,
            alias_resolutions=[row["alias_resolution"] for row in path_rows if row.get("alias_resolution")],
        ).to_dict()
    return results
