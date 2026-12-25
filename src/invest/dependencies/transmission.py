"""Quantitative transmission, shock evaluation, break-even analysis and uncertainty ranges."""

from __future__ import annotations

from dataclasses import dataclass

from ..errors import UnitMismatchError, ValidationError
from ..units import Quantity
from .direction import direction_components
from .factors import EconomicFactorRegistry
from .graph import CompiledGraph, ResearchGraph
from .model import CompanyBusinessMap, DependencyEdge


@dataclass
class FactorShock:
    """A shock to one canonical economic factor."""

    factor_id: str
    delta: float
    unit: str
    label: str
    start_period: int = 0
    duration_periods: int | None = None
    path_deltas: dict[int, float] | None = None


def parse_shock(
    factor_id: str,
    spec: str,
    registry: EconomicFactorRegistry,
    *,
    start_period: int = 0,
    duration_periods: int | None = None,
) -> FactorShock:
    """Parse CLI/fixture shock specs: raw number, +10pct (relative) or +5pp (percentage points)."""
    factor_id, _alias = registry.resolve_factor_id(factor_id)
    factor = registry.factor(factor_id)
    baseline = registry.latest_value(factor_id)
    text = str(spec).strip().replace(" ", "")
    if not text:
        raise ValidationError("shock spec cannot be empty")
    if text.endswith("pp") or text.endswith("pct") or text.endswith("%"):
        suffix = "pct" if text.endswith("%") else ("pp" if text.endswith("pp") else "pct")
        raw = text[: -len(suffix)]
        try:
            amount = float(raw)
        except ValueError as exc:
            raise ValidationError(f"invalid shock spec for {factor_id}: {spec}") from exc
        if suffix == "pct":
            if baseline is None:
                raise ValidationError(f"relative shock for {factor_id} requires a baseline value")
            # Relative shock semantics: pct changes factor level; percent-level factors use percentage points explicitly with pp.
            delta = float(baseline) * amount / 100.0
            label = f"{amount:+g}% relative ({delta:+.4g} {factor.unit})"
        else:
            delta = amount
            if factor.unit == "fraction":
                delta = amount / 100.0
            label = f"{amount:+g} percentage points"
        return FactorShock(factor_id=factor_id, delta=delta, unit=factor.unit, label=label, start_period=start_period, duration_periods=duration_periods)
    try:
        delta = float(text)
    except ValueError as exc:
        raise ValidationError(f"invalid shock spec for {factor_id}: {spec}") from exc
    return FactorShock(factor_id=factor_id, delta=delta, unit=factor.unit, label=f"{delta:+g} {factor.unit}", start_period=start_period, duration_periods=duration_periods)


def _compare(value: float, operator: str, threshold: float) -> bool:
    if operator in (">=", "ge"):
        return value >= threshold
    if operator in (">", "gt"):
        return value > threshold
    if operator in ("<=", "le"):
        return value <= threshold
    if operator in ("<", "lt"):
        return value < threshold
    return False


def _protection_factor(edge: DependencyEdge) -> float:
    hedge = edge.hedge_coverage if edge.hedge_coverage is not None else 0.0
    pass_through = edge.pass_through if edge.pass_through is not None else 0.0
    hedge = min(1.0, max(0.0, float(hedge)))
    pass_through = min(1.0, max(0.0, float(pass_through)))
    return (1.0 - hedge) * (1.0 - pass_through)


def _sensitivity_value(edge: DependencyEdge, kind: str = "base") -> float | None:
    sensitivity = edge.sensitivity or {}
    value = sensitivity.get(kind)
    return float(value) if value is not None else None


def _node_baseline(compiled: CompiledGraph, node_id: str, registry: EconomicFactorRegistry, scenario: str) -> float | None:
    metadata = compiled.node_metadata.get(node_id, {})
    if metadata.get("kind") == "shared_factor":
        observation = registry.latest(node_id, scenario=scenario)
        if observation is not None and observation.value is not None:
            return float(observation.value)
        observation = registry.latest(node_id, scenario="baseline")
        if observation is not None and observation.value is not None:
            return float(observation.value)
    baseline = metadata.get("baseline_value")
    return float(baseline) if baseline is not None else None


def simulate_shock(  # pylint: disable=too-many-locals,too-many-branches,too-many-statements,too-many-nested-blocks
    compiled: CompiledGraph,
    registry: EconomicFactorRegistry,
    companies: dict[str, CompanyBusinessMap],
    shocks: list[FactorShock],
    *,
    decision_threshold_pct_operating_profit: float = 10.0,
) -> dict:
    """Propagate factor shocks through the compiled DAG and report driver/financial impacts."""
    edges_by_id = {edge.edge_id: edge for edge in compiled.active_edges}
    incoming: dict[tuple[str, int], list[dict]] = {}
    for item in compiled.instance_edges:
        target = (item["to"].rsplit("@", 1)[0], int(item["to"].rsplit("@", 1)[1]))
        incoming.setdefault(target, []).append(item)

    delta_map: dict[tuple[str, int], float] = {}
    low_map: dict[tuple[str, int], float] = {}
    high_map: dict[tuple[str, int], float] = {}
    threshold_events: list[dict] = []
    qualitative: list[dict] = []
    edge_contributions: dict[str, dict[int, dict]] = {}
    factor_deltas: dict[str, dict[int, float]] = {}
    extrapolation_events: list[dict] = []
    empirical_model_usage: dict[str, dict] = {}

    alias_resolutions: list[dict] = []
    resolved_shocks: list[FactorShock] = []
    for shock in shocks:
        resolved_id, alias = registry.resolve_factor_id(shock.factor_id)
        if resolved_id not in {factor.factor_id for factor in registry.factors()}:
            candidates = registry.basis_variant_candidates(shock.factor_id)
            raise ValidationError(
                f"unknown shock factor: {shock.factor_id}"
                + (f" (basis-variant candidates registered: {candidates}; not an eligible level/spot alias for this concept)" if candidates else "")
            )
        if alias:
            alias_resolutions.append(alias)
            shock = FactorShock(
                factor_id=resolved_id,
                delta=shock.delta,
                unit=shock.unit,
                label=shock.label,
                start_period=shock.start_period,
                duration_periods=shock.duration_periods,
                path_deltas=shock.path_deltas,
            )
        resolved_shocks.append(shock)
    shocks = resolved_shocks

    for shock in shocks:
        if shock.path_deltas is not None:
            for period in compiled.periods:
                delta_value = shock.path_deltas.get(period, 0.0)
                if abs(delta_value) > 1e-15:
                    key = (shock.factor_id, period)
                    delta_map[key] = delta_map.get(key, 0.0) + delta_value
                    factor_deltas.setdefault(shock.factor_id, {})[period] = delta_map[key]
            continue
        duration = shock.duration_periods if shock.duration_periods is not None else compiled.horizon
        for period in compiled.periods:
            if shock.start_period <= period < shock.start_period + duration:
                key = (shock.factor_id, period)
                delta_map[key] = delta_map.get(key, 0.0) + shock.delta
                factor_deltas.setdefault(shock.factor_id, {})[period] = delta_map[key]

    for node_id, period in compiled.ordered_instances:
        key = (node_id, period)
        for item in incoming.get(key, []):
            edge = edges_by_id.get(item["edge_id"])
            if edge is None:
                continue
            cause_key = (edge.cause_id, int(item["source_period"]))
            cause_delta = delta_map.get(cause_key, 0.0)
            cause_low = low_map.get(cause_key, cause_delta)
            cause_high = high_map.get(cause_key, cause_delta)
            if edge.relationship == "qualitative" or _sensitivity_value(edge, "base") is None:
                if abs(cause_delta) > 1e-12:
                    qualitative.append(
                        {
                            "edge_id": edge.edge_id,
                            "company_id": edge.company_id,
                            "cause_id": edge.cause_id,
                            "effect_id": edge.effect_id,
                            "period": period,
                            "direction": edge.direction,
                            "direction_status": edge.direction_status,
                            "direction_components": direction_components(edge.direction, edge.direction_status, edge.effect_id, edge.financial_line),
                            "mechanism": edge.mechanism,
                            "financial_line": edge.financial_line,
                            "affected_share": edge.affected_share,
                            "supporting_evidence_ids": edge.supporting_evidence_ids,
                            "note": "No quantitative coefficient is supported by evidence; dependency remains qualitative/unresolved. See break-even gap analysis.",
                        }
                    )
                continue
            if edge.direction == 0:
                if abs(cause_delta) > 1e-12:
                    qualitative.append(
                        {
                            "edge_id": edge.edge_id,
                            "company_id": edge.company_id,
                            "cause_id": edge.cause_id,
                            "effect_id": edge.effect_id,
                            "period": period,
                            "direction": edge.direction,
                            "direction_status": edge.direction_status,
                            "direction_components": direction_components(edge.direction, edge.direction_status, edge.effect_id, edge.financial_line),
                            "mechanism": edge.mechanism,
                            "financial_line": edge.financial_line,
                            "affected_share": edge.affected_share,
                            "supporting_evidence_ids": edge.supporting_evidence_ids,
                            "note": "Direction is unknown/ambiguous; no numerical transmission is applied and no favorable sign is inferred.",
                        }
                    )
                continue
            # Convert cause delta from node units into edge factor units when required.
            cause_unit = compiled.node_metadata.get(edge.cause_id, {}).get("unit") or edge.factor_unit
            if cause_unit == edge.factor_unit:
                converted_delta, converted_low, converted_high = cause_delta, cause_low, cause_high
            else:
                converted_delta = Quantity(cause_delta, cause_unit).to(edge.factor_unit)
                converted_low = Quantity(cause_low, cause_unit).to(edge.factor_unit)
                converted_high = Quantity(cause_high, cause_unit).to(edge.factor_unit)
            share = 1.0 if edge.affected_share is None else float(edge.affected_share)
            protection = _protection_factor(edge)
            base_sens = _sensitivity_value(edge, "base") or 0.0
            low_sens = _sensitivity_value(edge, "low") if _sensitivity_value(edge, "low") is not None else base_sens
            high_sens = _sensitivity_value(edge, "high") if _sensitivity_value(edge, "high") is not None else base_sens
            multiplier = 1.0
            extra_impact = 0.0
            cause_level = _node_baseline(compiled, edge.cause_id, registry, compiled.scenario)
            if cause_level is not None:
                cause_level += converted_delta
                empirical_audit = (edge.calculation_audit or {}).get("empirical") if edge.estimation_method.startswith("C_") else None
                if empirical_audit and abs(converted_delta) > 1e-15:
                    applicable = empirical_audit.get("applicable_range") or {}
                    level_min = applicable.get("independent_level_min")
                    level_max = applicable.get("independent_level_max")
                    if level_min is not None and level_max is not None:
                        scope = empirical_audit.get("geographic_scope") or {}
                        extrapolated = cause_level < float(level_min) - 1e-9 or cause_level > float(level_max) + 1e-9
                        usage = empirical_model_usage.setdefault(
                            edge.edge_id,
                            {
                                "edge_id": edge.edge_id,
                                "applicable_range": applicable,
                                "geographic_scope": scope,
                                "statistical_limitations": empirical_audit.get("statistical_limitations", []),
                                "uncertainty_range": {
                                    "low": edge.sensitivity.get("low"),
                                    "base": edge.sensitivity.get("base"),
                                    "high": edge.sensitivity.get("high"),
                                    "unit": edge.sensitivity.get("unit"),
                                },
                                "causal_status": edge.causal_status,
                                "periods": [],
                                "extrapolation_flagged": False,
                            },
                        )
                        usage["periods"].append(
                            {
                                "period": period,
                                "cause_level": cause_level,
                                "observed_range": [level_min, level_max],
                                "extrapolated": extrapolated,
                            }
                        )
                        if extrapolated:
                            usage["extrapolation_flagged"] = True
                            extrapolation_events.append(
                                {
                                    "edge_id": edge.edge_id,
                                    "period": period,
                                    "factor_id": edge.cause_id,
                                    "cause_level": cause_level,
                                    "applicable_range": [level_min, level_max],
                                    "geographic_scope": scope,
                                    "warning": "empirical_relationship_used_outside_observed_range",
                                }
                            )
                for threshold in edge.thresholds or []:
                    threshold_value = threshold.get("value")
                    if threshold_value is None:
                        continue
                    operator = str(threshold.get("operator", ">="))
                    if _compare(cause_level, operator, float(threshold_value)):
                        threshold_events.append(
                            {
                                "edge_id": edge.edge_id,
                                "company_id": edge.company_id,
                                "factor_id": edge.cause_id,
                                "period": period,
                                "observed_level": cause_level,
                                "threshold": threshold,
                                "effect": threshold.get("effect", "threshold_crossed"),
                            }
                        )
                        multiplier *= float(threshold.get("sensitivity_multiplier", 1.0))
                        extra_impact += float(threshold.get("additional_impact", 0.0))
            base_contrib = edge.direction * base_sens * converted_delta * share * protection * multiplier + extra_impact * edge.direction
            low_contrib = edge.direction * low_sens * converted_low * share * protection * multiplier + extra_impact * edge.direction
            high_contrib = edge.direction * high_sens * converted_high * share * protection * multiplier + extra_impact * edge.direction
            delta_map[key] = delta_map.get(key, 0.0) + base_contrib
            low_map[key] = low_map.get(key, 0.0) + low_contrib
            high_map[key] = high_map.get(key, 0.0) + high_contrib
            record = edge_contributions.setdefault(edge.edge_id, {}).setdefault(
                period,
                {
                    "edge_id": edge.edge_id,
                    "company_id": edge.company_id,
                    "cause_id": edge.cause_id,
                    "effect_id": edge.effect_id,
                    "period": period,
                    "financial_line": edge.financial_line,
                    "delta_base": 0.0,
                    "delta_low": 0.0,
                    "delta_high": 0.0,
                    "source_period": int(item["source_period"]),
                    "mechanism": edge.mechanism,
                    "affected_share": edge.affected_share,
                    "hedge_coverage": edge.hedge_coverage,
                    "pass_through": edge.pass_through,
                    "time_lag": edge.lag_periods,
                    "duration_periods": edge.duration_periods,
                    "contradictory_evidence_ids": edge.contradictory_evidence_ids,
                    "estimation_method": edge.estimation_method,
                    "evidence_class": edge.evidence_class,
                    "causal_status": edge.causal_status,
                    "direction": edge.direction,
                    "direction_status": edge.direction_status,
                    "direction_components": direction_components(edge.direction, edge.direction_status, edge.effect_id, edge.financial_line),
                    "reconciliation": dict((edge.calculation_audit or {}).get("reconciliation") or {}),
                },
            )
            record["delta_base"] += base_contrib
            record["delta_low"] += low_contrib
            record["delta_high"] += high_contrib

    # Aggregate company operating-driver and financial-estimate impacts.
    company_impacts: dict[str, dict] = {}
    for company_id, company in companies.items():
        node_changes: dict[str, dict[int, dict]] = {}
        for (node_id, period), delta in sorted(delta_map.items()):
            metadata = compiled.node_metadata.get(node_id, {})
            if metadata.get("company_id") != company_id or metadata.get("kind") == "shared_factor":
                continue
            node_changes.setdefault(node_id, {})[period] = {
                "delta": delta,
                "low": low_map.get((node_id, period), delta),
                "high": high_map.get((node_id, period), delta),
                "unit": metadata.get("unit"),
                "name": metadata.get("name", node_id),
                "financial_line": metadata.get("financial_line"),
            }
        financial_changes: dict[str, dict[int, dict]] = {}
        for node_id, periods in node_changes.items():
            metadata = compiled.node_metadata.get(node_id, {})
            line = metadata.get("financial_line")
            if not line:
                continue
            for period, change in periods.items():
                bucket = financial_changes.setdefault(line, {}).setdefault(
                    period,
                    {"baseline": company.financial_estimates.get(line), "delta": 0.0, "low": 0.0, "high": 0.0, "unit": company.unit, "affected_nodes": []},
                )
                bucket["delta"] += change["delta"]
                bucket["low"] += change["low"]
                bucket["high"] += change["high"]
                bucket["affected_nodes"].append(node_id)
        for periods in financial_changes.values():
            for bucket in periods.values():
                if bucket["baseline"] is not None:
                    bucket["baseline_after"] = bucket["baseline"] + bucket["delta"]
                    bucket["change_pct"] = (bucket["delta"] / abs(float(bucket["baseline"])) * 100.0) if float(bucket["baseline"]) != 0 else None
                else:
                    bucket["baseline_after"] = None
                    bucket["change_pct"] = None
        company_impacts[company_id] = {
            "company_id": company_id,
            "company": company.name,
            "unit": company.unit,
            "operating_driver_changes": [
                {
                    "node_id": node_id,
                    "name": compiled.node_metadata.get(node_id, {}).get("name", node_id),
                    "kind": compiled.node_metadata.get(node_id, {}).get("kind"),
                    "unit": compiled.node_metadata.get(node_id, {}).get("unit"),
                    "changes": [{"period": period, **change} for period, change in sorted(periods.items())],
                }
                for node_id, periods in sorted(node_changes.items())
            ],
            "financial_estimate_changes": {line: {"periods": [{"period": period, **bucket} for period, bucket in sorted(periods.items())]} for line, periods in sorted(financial_changes.items())},
            "qualitative_dependencies": [item for item in qualitative if item["company_id"] == company_id],
        }

    # Break-even analysis: required coefficient/move to reach decision-relevant profit change.
    break_even: list[dict] = []
    for edge in compiled.active_edges:
        company = companies.get(edge.company_id)
        if company is None:
            continue
        op_baseline = company.financial_estimates.get("operating_profit")
        if op_baseline is None:
            continue
        threshold_amount = abs(float(op_baseline)) * decision_threshold_pct_operating_profit / 100.0
        # Use the peak absolute shock reaching this cause (direct factor shock or upstream propagation).
        # For intermediate nodes use propagated deltas at the cause node.
        peak_cause = 0.0
        for period in compiled.periods:
            for (node_id, node_period), delta in delta_map.items():
                if node_id == edge.cause_id and node_period == period and abs(delta) > abs(peak_cause):
                    peak_cause = delta
        if abs(peak_cause) < 1e-15:
            continue
        cause_unit = compiled.node_metadata.get(edge.cause_id, {}).get("unit") or edge.factor_unit
        try:
            converted_peak = peak_cause if cause_unit == edge.factor_unit else Quantity(peak_cause, cause_unit).to(edge.factor_unit)
        except (UnitMismatchError, ValidationError):
            converted_peak = peak_cause
        share = 1.0 if edge.affected_share is None else float(edge.affected_share)
        protection = _protection_factor(edge)
        base_sens = _sensitivity_value(edge, "base")
        row = {
            "edge_id": edge.edge_id,
            "company_id": edge.company_id,
            "financial_line": edge.financial_line,
            "decision_threshold_operating_profit_change": threshold_amount,
            "threshold_pct_operating_profit": decision_threshold_pct_operating_profit,
            "observed_factor_delta": converted_peak,
            "factor_unit": edge.factor_unit,
            "coefficient_status": "known" if base_sens is not None and base_sens != 0 and edge.direction != 0 else ("direction_unknown" if edge.direction == 0 else "unknown"),
            "direction_status": edge.direction_status,
        }
        if base_sens is None or base_sens == 0 or edge.direction == 0:
            required_sensitivity = threshold_amount / abs(converted_peak) / max(share * protection, 1e-9)
            row.update(
                {
                    "required_impact_per_factor_unit": required_sensitivity,
                    "gap": "coefficient unknown (direction may also be unknown); cannot compute break-even factor move from evidence, only required sensitivity per unit shown",
                }
            )
        else:
            effective = abs(edge.direction * base_sens * share * protection)
            required_move = threshold_amount / effective if effective > 0 else None
            row.update(
                {
                    "effective_impact_per_factor_unit": effective,
                    "required_factor_move_for_threshold": required_move,
                    "gap_factor_move": (required_move - abs(converted_peak)) if required_move is not None else None,
                    "gap": "known coefficient; break-even factor move computed and compared with observed shock",
                }
            )
        break_even.append(row)

    # Per-edge activation facts for lifecycle reporting (WP-C1).  An edge is
    # scenario-activated only when a non-zero delta actually reaches its cause
    # node in this simulation; a compiled edge with no cause delta is inactive.
    edge_lifecycle: list[dict] = []
    for edge in compiled.active_edges:
        cause_deltas = [abs(float(delta)) for (node_id, _period), delta in delta_map.items() if node_id == edge.cause_id]
        peak_cause_delta = max(cause_deltas) if cause_deltas else 0.0
        contribution_periods = edge_contributions.get(edge.edge_id, {})
        peak_contribution = 0.0
        for values in contribution_periods.values():
            peak_contribution = max(
                peak_contribution,
                abs(float(values.get("delta_base", 0.0))),
                abs(float(values.get("delta_low", 0.0))),
                abs(float(values.get("delta_high", 0.0))),
            )
        quantified_edge = _sensitivity_value(edge, "base") is not None and edge.relationship != "qualitative" and edge.direction != 0
        edge_lifecycle.append(
            {
                "edge_id": edge.edge_id,
                "company_id": edge.company_id,
                "cause_id": edge.cause_id,
                "effect_id": edge.effect_id,
                "financial_line": edge.financial_line,
                "quantified": bool(_sensitivity_value(edge, "base") is not None),
                "compiled_active": True,
                "scenario_activated": bool(peak_cause_delta > 1e-12),
                "peak_cause_delta": peak_cause_delta,
                "peak_contribution": peak_contribution,
                "affects_financial_statements": bool(peak_contribution > 1e-12),
                "is_identity_propagation": bool((edge.lifecycle or {}).get("is_identity_propagation")),
                "originating_cause_id": (edge.lifecycle or {}).get("originating_cause_id", edge.cause_id),
                "blocked_reason": (
                    None
                    if peak_contribution > 1e-12
                    else (
                        "qualitative_no_coefficient"
                        if _sensitivity_value(edge, "base") is None or edge.relationship == "qualitative"
                        else "direction_unknown"
                        if edge.direction == 0
                        else "zero_shock_delta"
                        if peak_cause_delta > 1e-12
                        else "no_scenario_path_for_cause"
                    )
                ),
                "break_even_row_present": any(row["edge_id"] == edge.edge_id for row in break_even),
                "quantified_effective": bool(quantified_edge),
            }
        )

    return {
        "scenario": compiled.scenario,
        "horizon": compiled.horizon,
        "period_labels": [f"Q{period + 1}" for period in compiled.periods],
        "shocks": [
            {"factor_id": shock.factor_id, "delta": shock.delta, "unit": shock.unit, "label": shock.label, "start_period": shock.start_period, "duration_periods": shock.duration_periods}
            for shock in shocks
        ],
        "factor_deltas": {factor_id: {f"Q{period + 1}": delta for period, delta in periods.items()} for factor_id, periods in sorted(factor_deltas.items())},
        "company_impacts": {company_id: company_impacts[company_id] for company_id in sorted(company_impacts)},
        "edge_contributions": [
            {"edge_id": edge_id, "periods": [{"period": period, **values} for period, values in sorted(periods.items())]} for edge_id, periods in sorted(edge_contributions.items())
        ],
        "threshold_events": threshold_events,
        "qualitative_impacts": qualitative,
        "break_even": break_even,
        "extrapolation_events": extrapolation_events,
        "empirical_model_usage": list(empirical_model_usage.values()),
        "double_counting_controls": {
            "duplicates_removed": compiled.duplicates_removed,
            "overlap_resolutions": compiled.overlap_resolutions,
        },
        "edge_lifecycle": edge_lifecycle,
        "factor_alias_resolutions": alias_resolutions,
        "identity_propagation_edge_ids": list(compiled.identity_propagation_edge_ids),
    }


def evaluate_scenarios(
    compiler,
    graph: ResearchGraph,
    registry: EconomicFactorRegistry,
    companies: dict[str, CompanyBusinessMap],
    shocks: list[FactorShock],
    *,
    horizon: int = 4,
) -> dict:
    """Compile and evaluate a baseline plus each shared scenario path."""
    scenario_ids = ["baseline"] + [path["path_id"] for path in registry.scenario_paths]
    results = {}
    for scenario in scenario_ids:
        try:
            compiled = compiler.compile(graph, scenario=scenario, horizon=horizon)
            results[scenario] = {
                "compiled": compiled.to_dict(),
                "shock_result": simulate_shock(compiled, registry, companies, shocks),
            }
        except ValidationError as exc:
            results[scenario] = {"error": str(exc)}
    return results
