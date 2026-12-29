"""Exploratory research graph and deterministic scenario/horizon DAG compilation."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field

from ..errors import CycleError, UnitMismatchError, ValidationError
from ..units import Quantity
from .factors import EconomicFactorRegistry
from .model import CompanyBusinessMap, DependencyEdge, DiscoveryConfig


@dataclass
class ResearchGraph:
    """Exploratory graph: accepts hypotheses and cycles before validation/compilation."""

    nodes: dict[str, dict] = field(default_factory=dict)
    edges: list[DependencyEdge] = field(default_factory=list)
    rejected_edges: list[dict] = field(default_factory=list)
    node_proposals: list[dict] = field(default_factory=list)

    def add_node(self, node: dict) -> None:
        """Add or merge a node description."""
        node_id = node["node_id"]
        if node_id in self.nodes:
            existing = dict(self.nodes[node_id])
            existing.update(node)
            self.nodes[node_id] = existing
        else:
            self.nodes[node_id] = dict(node)

    def add_edge(self, edge: DependencyEdge) -> None:
        """Add a validated or hypothesis edge to the research graph."""
        self.edges.append(edge)

    def reject_edge(self, edge_id: str, reason: str, payload: dict | None = None) -> None:
        """Record an edge proposal rejected during validation."""
        self.rejected_edges.append({"edge_id": edge_id, "reason": reason, "edge": payload or {}})

    def to_dict(self) -> dict:
        """Return a serializable research graph."""
        return {
            "nodes": [self.nodes[key] for key in sorted(self.nodes)],
            "edges": [edge.to_dict() for edge in sorted(self.edges, key=lambda item: item.edge_id)],
            "rejected_edges": list(self.rejected_edges),
            "node_proposals": list(self.node_proposals),
        }

    def find_cycles(self) -> list[dict]:
        """Return simple cycles in the exploratory graph (cycles are allowed during discovery)."""
        adjacency: dict[str, list[str]] = {}
        for edge in self.edges:
            adjacency.setdefault(edge.cause_id, []).append(edge.effect_id)
            adjacency.setdefault(edge.effect_id, [])
        cycles: list[dict] = []
        seen_signatures: set[tuple[str, ...]] = set()

        def dfs(node: str, stack: list[str], visited: set[str]) -> None:
            for neighbor in sorted(adjacency.get(node, [])):
                if neighbor in stack:
                    start = stack.index(neighbor)
                    route = [*stack[start:], neighbor]
                    # Canonicalize rotation to avoid reporting the same cycle from each starting node.
                    core = route[:-1]
                    rotations = [tuple(core[i:] + core[:i]) for i in range(len(core))]
                    signature = min(rotations)
                    if signature in seen_signatures:
                        continue
                    seen_signatures.add(signature)
                    cycle_edges = [edge for position in range(len(route) - 1) for edge in self.edges if edge.cause_id == route[position] and edge.effect_id == route[position + 1]]
                    total_lag = sum(max(0, edge.lag_periods) for edge in cycle_edges)
                    cycles.append(
                        {
                            "path": route,
                            "edges": [edge.edge_id for edge in cycle_edges],
                            "total_lag_periods": total_lag,
                            "representable_with_lags": total_lag > 0,
                            "classification": "time_lagged_feedback" if total_lag > 0 else "same_period_cycle",
                        }
                    )
                elif neighbor not in visited:
                    visited.add(neighbor)
                    stack.append(neighbor)
                    dfs(neighbor, stack, visited)
                    stack.pop()

        for node in sorted(adjacency):
            dfs(node, [node], {node})
        return cycles


def add_registry_factor_nodes(graph: ResearchGraph, registry: EconomicFactorRegistry, *, include_metadata: bool = True) -> None:
    """Add every factor in the registry to a research graph as a shared factor node."""
    for factor in registry.factors():
        node = {
            "node_id": factor.factor_id,
            "kind": "shared_factor",
            "name": factor.name,
            "unit": factor.unit,
        }
        if include_metadata:
            node.update(
                {
                    "description": factor.description,
                    "factor_key": factor.key,
                    "baseline_value": registry.latest_value(factor.factor_id),
                }
            )
        graph.add_node(node)


@dataclass
class CompiledGraph:
    """Deterministic calculation DAG for one scenario and horizon."""

    scenario: str
    horizon: int
    periods: list[int]
    nodes: dict[str, dict]
    ordered_instances: list[tuple[str, int]] = field(default_factory=list)
    instance_edges: list[dict] = field(default_factory=list)
    active_edges: list[DependencyEdge] = field(default_factory=list)
    pruned_edges: list[dict] = field(default_factory=list)
    duplicates_removed: list[dict] = field(default_factory=list)
    overlap_resolutions: list[dict] = field(default_factory=list)
    unit_errors: list[dict] = field(default_factory=list)
    feedback_loops: list[dict] = field(default_factory=list)
    rejected_edges: list[dict] = field(default_factory=list)
    node_metadata: dict[str, dict] = field(default_factory=dict)
    scenario_overrides_applied: list[dict] = field(default_factory=list)
    identity_propagation_edge_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        """Return a serializable compiled graph summary and DAG."""
        return {
            "scenario": self.scenario,
            "horizon": self.horizon,
            "period_labels": [f"Q{period + 1}" for period in self.periods],
            "topological_order": [f"{node}@{period}" for node, period in self.ordered_instances],
            "instance_edges": list(self.instance_edges),
            "active_edges": [edge.edge_id for edge in self.active_edges],
            "pruned_edges": list(self.pruned_edges),
            "duplicates_removed": list(self.duplicates_removed),
            "overlap_resolutions": list(self.overlap_resolutions),
            "unit_errors": list(self.unit_errors),
            "feedback_loops": list(self.feedback_loops),
            "rejected_edges": list(self.rejected_edges),
            "node_count": len(self.ordered_instances),
            "edge_count": len(self.instance_edges),
            "identity_propagation_edge_ids": list(self.identity_propagation_edge_ids),
            "is_dag": True,
        }


def would_create_cycle(edges, cause_id, effect_id) -> bool:
    """Return True if adding ``cause_id -> effect_id`` would close a directed cycle.

    ``edges`` may be an iterable of edge objects/dicts with ``cause_id`` /
    ``effect_id`` fields, or a :class:`ResearchGraph` (its ``edges`` are used).
    Reachability is checked from ``effect_id`` following existing edges: the
    new edge closes a cycle iff ``cause_id`` is reachable from ``effect_id``
    (including the self-loop case ``cause_id == effect_id``).
    """
    if hasattr(edges, "edges"):
        edges = edges.edges
    adjacency: dict[str, list[str]] = {}
    for edge in edges or []:
        if isinstance(edge, dict):
            cause = edge.get("cause_id")
            effect = edge.get("effect_id")
        else:
            cause = getattr(edge, "cause_id", None)
            effect = getattr(edge, "effect_id", None)
        if cause is None or effect is None:
            continue
        adjacency.setdefault(str(cause), []).append(str(effect))
    target = str(cause_id)
    stack = [str(effect_id)]
    seen: set[str] = set()
    while stack:
        current = stack.pop()
        if current == target:
            return True
        if current in seen:
            continue
        seen.add(current)
        stack.extend(adjacency.get(current, []))
    return False


def originating_cause_id(edge: DependencyEdge, edges_by_effect: dict[str, list[DependencyEdge]]) -> str:
    """Trace an edge's cause back to the originating (root) cause through internal nodes."""
    seen: set[str] = set()
    current = edge.cause_id
    while current not in seen:
        seen.add(current)
        upstream = edges_by_effect.get(current) or []
        if not upstream:
            return current
        # Deterministic: follow the smallest edge_id upstream edge.
        current = min(upstream, key=lambda item: item.edge_id).cause_id
    return current


def _mark_identity_propagation_edges(active_edges: list[DependencyEdge]) -> list[str]:
    """Mark edges whose cause is itself an internal effect node (derived propagation).

    Such edges are legitimate statement propagation in simulation, but their
    contribution is derived from the originating cause; schedule builders must
    exclude them when the upstream line is already carried in the FCFF
    schedule, otherwise the same originating shock is counted twice.
    """
    edges_by_effect: dict[str, list[DependencyEdge]] = {}
    for edge in active_edges:
        edges_by_effect.setdefault(edge.effect_id, []).append(edge)
    marked: list[str] = []
    for edge in active_edges:
        if edge.cause_id in edges_by_effect:
            root = originating_cause_id(edge, edges_by_effect)
            edge.lifecycle = {
                **(edge.lifecycle or {}),
                "is_identity_propagation": True,
                "originating_cause_id": root,
                "direct_cause_id": edge.cause_id,
            }
            marked.append(edge.edge_id)
        elif not (edge.lifecycle or {}).get("is_identity_propagation"):
            edge.lifecycle = {**(edge.lifecycle or {}), "is_identity_propagation": False, "originating_cause_id": edge.cause_id}
    return sorted(marked)


def _node_units(registry: EconomicFactorRegistry, companies: dict[str, CompanyBusinessMap], graph: ResearchGraph) -> dict[str, str]:
    del companies
    units = {}
    for factor in registry.factors():
        units[factor.factor_id] = factor.unit
    for node_id, node in graph.nodes.items():
        if node.get("unit"):
            units[node_id] = node["unit"]
    return units


class GraphCompiler:
    """Compile validated relationships into a DAG per scenario and horizon."""

    def __init__(self, registry: EconomicFactorRegistry, companies: dict[str, CompanyBusinessMap], config: DiscoveryConfig | None = None) -> None:
        """Initialize compiler with factor registry, company maps and config."""
        self.registry = registry
        self.companies = companies
        self.config = config or DiscoveryConfig()

    def _edge_impact_pct(self, edge: DependencyEdge) -> tuple[float | None, dict]:
        materiality = dict(edge.materiality or {})
        impact = materiality.get("potential_impact_pct_operating_profit")
        if impact is None:
            impact = materiality.get("potential_impact_pct")
        if impact is not None:
            return abs(float(impact)), materiality
        # If a coefficient and reference move exist, derive an explicit proxy and label it.
        sensitivity = edge.sensitivity or {}
        values = [abs(float(v)) for v in (sensitivity.get("low"), sensitivity.get("base"), sensitivity.get("high")) if v is not None]
        reference_move = materiality.get("reference_factor_move")
        company = self.companies.get(edge.company_id)
        op = company.financial_estimates.get("operating_profit") if company else None
        if values and reference_move is not None and op:
            impact_value = max(values) * abs(float(reference_move))
            pct = impact_value / abs(float(op)) * 100
            return pct, {**materiality, "derived_from": "max_sensitivity * reference_factor_move / baseline_operating_profit"}
        return None, materiality

    def _validate_units(self, edge: DependencyEdge, units: dict[str, str]) -> str | None:
        cause_unit = units.get(edge.cause_id)
        effect_unit = units.get(edge.effect_id)
        if cause_unit is None:
            return f"unknown cause node or factor {edge.cause_id!r}"
        if effect_unit is None:
            return f"unknown effect node {edge.effect_id!r}"
        if edge.factor_unit != cause_unit:
            try:
                Quantity(1.0, edge.factor_unit).to(cause_unit)
            except UnitMismatchError as exc:
                return f"factor unit mismatch: {exc}"
        if edge.effect_unit != effect_unit:
            try:
                Quantity(1.0, edge.effect_unit).to(effect_unit)
            except UnitMismatchError as exc:
                return f"effect unit mismatch: {exc}"
        sens_unit = (edge.sensitivity or {}).get("unit") or edge.effect_unit
        if sens_unit != effect_unit:
            try:
                Quantity(1.0, sens_unit).to(effect_unit)
            except UnitMismatchError as exc:
                return f"sensitivity unit mismatch: {exc}"
        return None

    @staticmethod
    def _has_quantitative_sensitivity(edge: DependencyEdge) -> bool:
        return isinstance(edge.sensitivity, dict) and edge.sensitivity.get("base") is not None

    @staticmethod
    def _method_specificity(edge: DependencyEdge) -> int:
        method = str(edge.estimation_method or "").upper()
        order = {"A": 6, "B": 5, "C": 4, "D": 3, "E": 2, "F": 1}
        for code, score in order.items():
            if method.startswith(code):
                return score
        return 0

    @staticmethod
    def _edge_rank(edge: DependencyEdge, priority: dict) -> tuple:
        confidence_rank = {"high": 3, "medium": 2, "low": 1}
        return (
            1 if GraphCompiler._has_quantitative_sensitivity(edge) else 0,
            GraphCompiler._method_specificity(edge),
            priority.get(edge.source, 0),
            len(edge.supporting_evidence_ids),
            1 if edge.status.startswith("validated") else 0,
            confidence_rank.get(str(edge.confidence).lower(), 0),
        )

    @staticmethod
    def _edge_summary(edge: DependencyEdge) -> dict:
        return {
            "edge_id": edge.edge_id,
            "estimation_method": edge.estimation_method,
            "status": edge.status,
            "source": edge.source,
            "basis_label": edge.basis_label,
            "sensitivity": dict(edge.sensitivity or {}),
            "direction": edge.direction,
            "direction_status": edge.direction_status,
            "supporting_evidence_ids": list(edge.supporting_evidence_ids),
            "calculation_audit": dict(edge.calculation_audit or {}),
        }

    def _dedupe_and_reconcile(
        self,
        edges: list[DependencyEdge],
    ) -> tuple[list[DependencyEdge], list[dict], list[dict]]:
        """Reconcile duplicates without discarding quantitative refinements or evidence.

        Classification distinctions:
        - duplicate_relationship: same cause/effect/mechanism with no refinement difference;
        - quantitative_refinement: a quantitative estimate refines a qualitative route;
        - alternative_estimate: same relationship with competing quantitative estimates;
        - overlapping_economic_effect: explicit overlap-group route reconciliation later.
        Evidence and dropped-edge provenance are merged into the retained edge and also kept in
        the duplicate ledger.
        """
        duplicates: list[dict] = []
        priority = {"deterministic": 3, "synthetic_fixture": 3, "ai_discovery": 2, "recorded_live_ai": 2, "m5_1_estimation": 2, "analyst_assumption": 1}
        grouped: dict[tuple, list[DependencyEdge]] = {}
        for edge in sorted(edges, key=lambda item: item.edge_id):
            key = (edge.company_id, edge.cause_id, edge.effect_id, edge.mechanism, edge.financial_line, edge.scenario)
            grouped.setdefault(key, []).append(edge)

        kept_stage1: list[DependencyEdge] = []
        for _key, members in sorted(grouped.items()):
            if len(members) == 1:
                kept_stage1.append(copy.deepcopy(members[0]))
                continue
            quantitative = [edge for edge in members if self._has_quantitative_sensitivity(edge)]

            def _best(candidates):
                best_rank = max(self._edge_rank(item, priority) for item in candidates)
                return min((item for item in candidates if self._edge_rank(item, priority) == best_rank), key=lambda item: item.edge_id)

            primary = _best(quantitative) if quantitative else _best(members)
            merged = copy.deepcopy(primary)
            evidence_union = sorted({eid for member in members for eid in (member.supporting_evidence_ids or [])})
            merged.supporting_evidence_ids = evidence_union
            dropped_members = [member for member in members if member.edge_id != primary.edge_id]
            relation = {
                "kept_edge_id": primary.edge_id,
                "superseded_edge_ids": sorted(member.edge_id for member in dropped_members),
                "merged_evidence_ids": evidence_union,
                "relationships": [],
            }
            for dropped in dropped_members:
                both_quant = self._has_quantitative_sensitivity(primary) and self._has_quantitative_sensitivity(dropped)
                if both_quant:
                    same_estimate = (
                        primary.estimation_method == dropped.estimation_method
                        and primary.sensitivity.get("base") == dropped.sensitivity.get("base")
                        and primary.sensitivity.get("low") == dropped.sensitivity.get("low")
                        and primary.sensitivity.get("high") == dropped.sensitivity.get("high")
                        and primary.direction == dropped.direction
                    )
                    classification = "duplicate_relationship" if same_estimate else "alternative_estimate"
                    reason = "duplicate_quantitative_relationship" if same_estimate else "alternative_quantitative_estimates_reconciled_to_higher_specificity_estimate"
                elif self._has_quantitative_sensitivity(primary):
                    classification = "quantitative_refinement"
                    reason = "qualitative_route_refined_by_quantitative_estimate; evidence and provenance preserved"
                else:
                    classification = "duplicate_relationship"
                    reason = "duplicate_dependency_same_cause_effect_mechanism"
                relation["relationships"].append({"dropped_edge_id": dropped.edge_id, "classification": classification, "reason": reason})
                duplicates.append(
                    {
                        "kept_edge_id": primary.edge_id,
                        "dropped_edge_id": dropped.edge_id,
                        "classification": classification,
                        "reason": reason,
                        "kept_edge_summary": self._edge_summary(primary),
                        "dropped_edge_summary": self._edge_summary(dropped),
                        "merged_evidence_ids": sorted(set(primary.supporting_evidence_ids or []) | set(dropped.supporting_evidence_ids or [])),
                    }
                )
            if dropped_members:
                audit = dict(merged.calculation_audit or {})
                audit["reconciliation"] = relation
                merged.calculation_audit = audit
                merged.route_note = (merged.route_note + " | " if merged.route_note else "") + "quantitative_refinement_preserved_over_qualitative:" + ",".join(relation["superseded_edge_ids"])
            kept_stage1.append(merged)

        overlap_resolutions: list[dict] = []
        groups: dict[tuple, list[DependencyEdge]] = {}
        ungrouped: list[DependencyEdge] = []
        for edge in kept_stage1:
            if edge.overlap_group:
                groups.setdefault((edge.company_id, edge.effect_id, edge.overlap_group), []).append(edge)
            else:
                ungrouped.append(edge)
        reconciled: list[DependencyEdge] = list(ungrouped)
        role_priority = {"all_in": 4, "hedge_offset": 4, "independent_invoice": 4, "component": 2, "duplicate_route": 1, "alternative": 1}
        for (company_id, effect_id, group), members in sorted(groups.items()):
            if len(members) == 1:
                reconciled.extend(members)
                continue
            additive_roles = {"hedge_offset", "independent_invoice"}
            has_all_in = any(edge.reconciliation_role == "all_in" for edge in members)
            if has_all_in:
                keep = [edge for edge in members if edge.reconciliation_role in ("all_in", "hedge_offset", "independent_invoice")]
                drop = [edge for edge in members if edge not in keep]
                reason = "all_in_route_replaces_component_routes_to_prevent_double_counting"
            else:
                duplicate_routes = [edge for edge in members if edge.reconciliation_role in ("duplicate_route", "alternative")]
                if duplicate_routes:
                    base = [edge for edge in members if edge.reconciliation_role not in ("duplicate_route", "alternative")]
                    if not base:
                        selected = max(members, key=lambda edge: (role_priority.get(edge.reconciliation_role, 0), len(edge.supporting_evidence_ids), edge.edge_id))
                        base = [selected]
                    keep = base
                    drop = [edge for edge in members if edge not in keep]
                    reason = "alternative_duplicate_route_replaced"
                else:
                    keep = members
                    drop = []
                    reason = "additive_components_preserved"
            reconciled.extend(keep)
            if drop:
                overlap_resolutions.append(
                    {
                        "company_id": company_id,
                        "effect_id": effect_id,
                        "overlap_group": group,
                        "classification": "overlapping_economic_effect",
                        "kept_edge_ids": [edge.edge_id for edge in sorted(keep, key=lambda item: item.edge_id)],
                        "dropped_edge_ids": [edge.edge_id for edge in sorted(drop, key=lambda item: item.edge_id)],
                        "dropped_edges": [self._edge_summary(edge) for edge in sorted(drop, key=lambda item: item.edge_id)],
                        "reason": reason,
                        "additive_roles_allowed": sorted(additive_roles),
                    }
                )
        reconciled.sort(key=lambda item: item.edge_id)
        return reconciled, duplicates, overlap_resolutions

    def _prune_materiality(self, edges: list[DependencyEdge]) -> tuple[list[DependencyEdge], list[dict]]:
        """Prune immaterial edges after aggregating by shared cause; keep unknown/critical exposures."""
        by_cause: dict[str, list[tuple[DependencyEdge, float | None, dict]]] = {}
        for edge in edges:
            impact, materiality = self._edge_impact_pct(edge)
            by_cause.setdefault(edge.cause_id, []).append((edge, impact, materiality))
        kept: list[DependencyEdge] = []
        pruned: list[dict] = []
        for cause_id, rows in sorted(by_cause.items()):
            known_impacts = [impact for _, impact, _ in rows if impact is not None]
            group_impact = sum(known_impacts) if known_impacts else None
            below_group = group_impact is not None and group_impact < self.config.min_impact_pct_operating_profit
            for edge, impact, materiality in rows:
                critical = bool(materiality.get("criticality")) or str(materiality.get("criticality")).lower() in ("high", "critical")
                unknown = impact is None
                if below_group and not critical and not unknown:
                    pruned.append(
                        {
                            "edge_id": edge.edge_id,
                            "cause_id": cause_id,
                            "reason": "below_materiality_threshold_after_shared_cause_aggregation",
                            "blocked_reason": "pruned_below_materiality",
                            "blocked_detail": (
                                f"aggregated impact {group_impact:.4g}% of operating profit is below the "
                                f"{self.config.min_impact_pct_operating_profit:.4g}% threshold for cause {cause_id!r}"
                            ),
                            "next_evidence": "evidence of larger affected share/exposure for this cause, or retain as immaterial disclosure only",
                            "aggregated_impact_pct_operating_profit": group_impact,
                            "threshold_pct": self.config.min_impact_pct_operating_profit,
                            "edge_impact_pct": impact,
                        }
                    )
                    continue
                if unknown and not critical:
                    # Unknown impact is preserved as unresolved, never silently pruned.
                    edge.materiality = {**materiality, "materiality_status": "unknown_preserved_for_review"}
                kept.append(edge)
        kept.sort(key=lambda item: item.edge_id)
        return kept, pruned

    @staticmethod
    def _apply_scenario_overrides(edge: DependencyEdge, scenario: str) -> tuple[DependencyEdge | None, dict | None]:
        """Return a scenario-specific copy of an edge when justified overrides exist."""
        overrides = (edge.scenario_overrides or {}).get(scenario)
        if not overrides:
            return edge, None
        if overrides.get("active") is False:
            return None, {
                "edge_id": edge.edge_id,
                "scenario": scenario,
                "active": False,
                "reason": overrides.get("reason", "inactive_in_scenario"),
            }
        working = copy.deepcopy(edge)
        applied_keys = []
        for key in (
            "affected_share",
            "pass_through",
            "hedge_coverage",
            "hedge_basis",
            "substitution",
            "lag_periods",
            "duration_periods",
            "locked_until_period",
            "thresholds",
            "relationship",
            "financial_line",
            "route_note",
        ):
            if key in overrides:
                setattr(working, key, overrides[key])
                applied_keys.append(key)
        if "sensitivity" in overrides and isinstance(overrides["sensitivity"], dict):
            merged = dict(working.sensitivity)
            merged.update(overrides["sensitivity"])
            merged.setdefault("unit", working.sensitivity.get("unit") or working.effect_unit)
            working.sensitivity = merged
            applied_keys.append("sensitivity")
        if applied_keys or overrides.get("reason"):
            working.route_note = (working.route_note + " | " if working.route_note else "") + f"scenario_override:{scenario}"
        return working, {
            "edge_id": edge.edge_id,
            "scenario": scenario,
            "active": True,
            "applied_fields": applied_keys,
            "reason": overrides.get("reason", ""),
        }

    def compile(  # pylint: disable=too-many-branches
        self, graph: ResearchGraph, *, scenario: str = "baseline", horizon: int = 4, raise_on_cycle: bool = True
    ) -> CompiledGraph:
        """Compile validated edges into a time-indexed DAG for a scenario and horizon."""
        if horizon < 1:
            raise ValidationError("horizon must be at least one period")
        periods = list(range(horizon))
        units = _node_units(self.registry, self.companies, graph)
        # Add company nodes from fixture data carried on the graph.
        for node in graph.nodes.values():
            if node.get("unit"):
                units[node["node_id"]] = node["unit"]
        calculation_statuses = {
            "validated",
            "validated_ai",
            "validated_assumption",
            "validated_empirical",
            "validated_qualitative",
            "validated_proxy",
        }
        overrides_applied: list[dict] = []
        accepted: list[DependencyEdge] = []
        unit_errors: list[dict] = []
        for source_edge in graph.edges:
            if source_edge.scenario not in (scenario, "all"):
                continue
            if source_edge.status not in calculation_statuses and not (self.config.include_hypothesis_edges_in_calculation and source_edge.status == "hypothesis"):
                continue
            edge, override_record = self._apply_scenario_overrides(source_edge, scenario)
            if override_record is not None:
                overrides_applied.append(override_record)
            if edge is None:
                continue
            error = self._validate_units(edge, units)
            if error:
                unit_errors.append(
                    {
                        "edge_id": edge.edge_id,
                        "reason": error,
                        "blocked_reason": "unit_mismatch",
                        "blocked_detail": error,
                        "next_evidence": "correct factor/effect units to the registered factor and node units, then recompile",
                    }
                )
                continue
            accepted.append(edge)
        deduped, duplicates, overlaps = self._dedupe_and_reconcile(accepted)
        active_edges, pruned = self._prune_materiality(deduped)
        identity_propagation_edge_ids = _mark_identity_propagation_edges(active_edges)
        feedback_loops = [cycle for cycle in graph.find_cycles() if cycle["representable_with_lags"]]

        # Build time-indexed instances. An edge with lag L maps cause@(t) to effect@(t+L).
        instances: dict[tuple[str, int], dict] = {}
        instance_edges: list[dict] = []
        for edge in active_edges:
            start = max(edge.lag_periods, edge.locked_until_period)
            for period in periods:
                if period < start or period >= start + max(1, edge.duration_periods):
                    continue
                source_period = period - edge.lag_periods
                if source_period < 0:
                    continue
                cause_instance = f"{edge.cause_id}@{source_period}"
                effect_instance = f"{edge.effect_id}@{period}"
                instances.setdefault((edge.cause_id, source_period), {"node_id": edge.cause_id, "period": source_period, "unit": units.get(edge.cause_id)})
                instances.setdefault((edge.effect_id, period), {"node_id": edge.effect_id, "period": period, "unit": units.get(edge.effect_id)})
                instance_edges.append(
                    {
                        "edge_id": edge.edge_id,
                        "from": cause_instance,
                        "to": effect_instance,
                        "source_period": source_period,
                        "target_period": period,
                        "lag_periods": edge.lag_periods,
                        "mechanism": edge.mechanism,
                        "financial_line": edge.financial_line,
                    }
                )

        # Topological sort on time-indexed instances; any same-period cycle is rejected.
        adjacency: dict[str, list[str]] = {}
        indegree: dict[str, int] = {}
        instance_keys = [f"{node_id}@{period}" for node_id, period in sorted(instances)]
        for key in instance_keys:
            adjacency.setdefault(key, [])
            indegree.setdefault(key, 0)
        for item in instance_edges:
            adjacency.setdefault(item["from"], []).append(item["to"])
            indegree[item["to"]] = indegree.get(item["to"], 0) + 1
        queue = sorted([key for key, degree in indegree.items() if degree == 0])
        ordered: list[str] = []
        while queue:
            current = queue.pop(0)
            ordered.append(current)
            for target in sorted(adjacency.get(current, [])):
                indegree[target] -= 1
                if indegree[target] == 0:
                    queue.append(target)
                    queue.sort()
        if len(ordered) != len(instance_keys):
            # Recover a cycle path for a useful error.
            remaining = [key for key in instance_keys if key not in set(ordered)]
            cycle_node = remaining[0]
            path = [cycle_node]
            current = cycle_node
            seen = {cycle_node}
            while True:
                next_nodes = [target for target in adjacency.get(current, []) if target in remaining]
                if not next_nodes:
                    break
                current = next_nodes[0]
                if current in seen:
                    path.append(current)
                    break
                seen.add(current)
                path.append(current)
            if raise_on_cycle:
                raise CycleError(tuple(path))
            ordered = sorted(instance_keys)

        ordered_instances = [(key.rsplit("@", 1)[0], int(key.rsplit("@", 1)[1])) for key in ordered]
        node_metadata: dict[str, dict] = {}
        for factor in self.registry.factors():
            node_metadata[factor.factor_id] = {
                "kind": "shared_factor",
                "name": factor.name,
                "unit": factor.unit,
                "baseline_value": self.registry.latest_value(factor.factor_id),
                "financial_line": None,
                "description": factor.description,
            }
        for node_id, node in graph.nodes.items():
            node_metadata[node_id] = {**node_metadata.get(node_id, {}), **node}
        return CompiledGraph(
            scenario=scenario,
            horizon=horizon,
            periods=periods,
            nodes={key: instances[key] for key in sorted(instances)},
            ordered_instances=ordered_instances,
            instance_edges=instance_edges,
            active_edges=active_edges,
            pruned_edges=pruned,
            duplicates_removed=duplicates,
            overlap_resolutions=overlaps,
            unit_errors=unit_errors,
            feedback_loops=feedback_loops,
            rejected_edges=list(graph.rejected_edges),
            node_metadata=node_metadata,
            scenario_overrides_applied=overrides_applied,
            identity_propagation_edge_ids=identity_propagation_edge_ids,
        )
