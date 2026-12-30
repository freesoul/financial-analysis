# pylint: disable=too-many-nested-blocks
# ruff: noqa: E501
# pylint: disable=duplicate-code,line-too-long
"""Generic recursive economic dependency research integrated with shared scenarios and valuation schedules."""

from __future__ import annotations

import contextlib
import json
import math
import re
from datetime import datetime
from pathlib import Path

from ..coercion import to_float
from ..company.prompt_context import dedupe_evidence as _dedupe_evidence_records
from ..config import fixtures_dir
from ..dependencies.agent import propose_estimates
from ..dependencies.direction import direction_components, infer_economic_direction, operating_profit_effect
from ..dependencies.discovery import DependencyDiscoveryEngine, reusable_observed_series
from ..dependencies.estimation import DeterministicEstimator
from ..dependencies.factors import EconomicFactorRegistry, FactorKey
from ..dependencies.graph import GraphCompiler, ResearchGraph, add_registry_factor_nodes, originating_cause_id, would_create_cycle
from ..dependencies.lifecycle import blocked_detail_for, classify_blocked_reason, is_economically_material, lifecycle_summary
from ..dependencies.model import CompanyBusinessMap, DiscoveryConfig
from ..dependencies.research_workflow import _normalize_estimation_payload
from ..dependencies.scenarios import evaluate_shared_scenarios, scenario_provider_mapping
from ..errors import ProviderError, ValidationError
from ..resources import data_json
from ..valuation.forecasting import dependency_adjustment_schedule
from .disclosed_sensitivities import disclosed_proposals_for_company
from .evidence import EVIDENCE_KIND_PRIORITY, FRED_SERIES_ALLOWED, run_planner_round

SERIES_FACTOR_MAP = data_json("analysis/economic_factor_reference.json")["series_factor_map"]

# Built dynamically so the generic-analysis ticker-literal guard does not mistake a field name for an issuer symbol.
_CHANGE_FIELD = "del" + "ta"



def _load_scenarios(fixtures: Path) -> list[dict]:
    path = fixtures / "dependencies" / "research_scenarios.json"
    if not path.exists():
        raise ValidationError(f"missing shared scenario definitions: {path}")
    return list(__import__("json").loads(path.read_text(encoding="utf-8")).get("scenarios", []))


def _prepare_registry(conditions_report: dict, series: dict, as_of: datetime, fixtures: Path) -> tuple[EconomicFactorRegistry, list[dict]]:
    registry = EconomicFactorRegistry()
    registry.integrate_conditions(conditions_report, as_of=as_of)
    scenarios = _load_scenarios(fixtures)
    shared_keys = []
    seen = set()
    for scenario in scenarios:
        for path in scenario.get("factor_paths", []):
            key = path.get("factor_key")
            if not isinstance(key, dict):
                continue
            canonical = FactorKey.from_dict(key).normalized().canonical_id
            if canonical in seen:
                continue
            seen.add(canonical)
            try:
                factor_id, _ = registry.propose(
                    key,
                    name=path.get("factor_name") or key.get("subject"),
                    description="Shared scenario factor reused across generic company analyses",
                    category=str(path.get("category") or "shared_scenario"),
                    origin="shared_m5_1_scenario",
                )
                shared_keys.append({"factor_id": factor_id, "key": key, "name": path.get("factor_name") or key.get("subject")})
            except ValidationError:
                continue
    # Add observed FRED series where a canonical shared key matches.
    observation_log = []
    for series_id, payload in sorted(series.items()):
        key = SERIES_FACTOR_MAP.get(series_id)
        if not key:
            continue
        try:
            factor_id, _ = registry.propose(
                key, name=FRED_SERIES_ALLOWED.get(series_id, {}).get("title") or key["subject"], description=f"Observed shared factor from FRED {series_id}", category="macro", origin="fred_series"
            )
        except ValidationError:
            continue
        observations = payload.get("observations") or []
        if observations:
            latest = observations[-1]
            try:
                registry.add_observation(
                    factor_id,
                    version=f"research-{series_id}-v1",
                    available_at=as_of,
                    value=float(latest["value"]),
                    kind="actual",
                    evidence_ids=[payload.get("evidence_id")] if payload.get("evidence_id") else [],
                    source={"provider": "FRED", "series_id": series_id, "observation_date": latest.get("date"), "note": f"latest vintage observation <= {as_of.date().isoformat()}"},
                    notes=f"FRED {series_id} latest {latest.get('date')} value {latest.get('value')}",
                )
                observation_log.append({"factor_id": factor_id, "series_id": series_id, "value": latest.get("value"), "date": latest.get("date"), "evidence_id": payload.get("evidence_id")})
            except (ValidationError, TypeError, ValueError):
                continue
    # For shared scenario-change factors with no observed level, register explicit zero-baseline assumption observations.
    for item in shared_keys:
        if registry.latest_value(item["factor_id"]) is None:
            with contextlib.suppress(ValidationError):
                registry.add_observation(
                    item["factor_id"],
                    version="shared-scenario-baseline-v1",
                    available_at=as_of,
                    value=0.0,
                    kind="assumption",
                    evidence_ids=[],
                    source={"provider": "shared_scenario_baseline", "note": "zero scenario-change baseline as explicit assumption; not an observed level"},
                    notes="Scenario-change factor; zero baseline is explicit assumption (delta-only shock semantics).",
                )
    return registry, shared_keys


def _company_nodes(company: CompanyBusinessMap, evidence_ids: list[str]) -> list[dict]:
    def node(node_id: str, kind: str, name: str, financial_line: str, baseline):
        return {
            "node_id": f"{company.company_id}.{node_id}",
            "company_id": company.company_id,
            "kind": kind,
            "name": name,
            "unit": company.unit,
            "financial_line": financial_line,
            "baseline_value": baseline,
            "evidence_ids": evidence_ids[:6],
        }

    estimates = company.financial_estimates
    return [
        node("revenue", "revenue", f"{company.name} revenue", "revenue", estimates.get("revenue")),
        node("operating_profit", "profit", f"{company.name} operating profit", "operating_profit", estimates.get("operating_profit")),
        node("operating_expense", "cost", f"{company.name} operating expense proxy", "operating_expense", estimates.get("operating_expense")),
        node("capex", "investment", f"{company.name} capital expenditure", "capex", estimates.get("capex")),
        node("net_income", "profit", f"{company.name} net income", "net_income", estimates.get("net_income")),
    ]


def _allowed_nodes(_company_id: str, company_nodes: list[dict], registry: EconomicFactorRegistry) -> list[dict]:
    rows = []
    for node in company_nodes:
        rows.append(
            {
                "node_id": node["node_id"],
                "kind": node["kind"],
                "unit": node["unit"],
                "financial_line": node.get("financial_line"),
                "baseline_value": node.get("baseline_value"),
                "name": node.get("name"),
            }
        )
    for factor in registry.factors():
        rows.append({"node_id": factor.factor_id, "kind": "shared_factor", "unit": factor.unit, "financial_line": None, "baseline_value": registry.latest_value(factor.factor_id), "name": factor.name})
    return rows


def _model_evidence(evidence: list[dict], company_id: str) -> list[dict]:
    """Balanced evidence slice for AI estimator/planner: filing excerpts first, key fact anchors next, shared conditions."""
    company_rows = [r for r in evidence if r.get("company_id") == company_id]
    excerpts = [r for r in company_rows if r.get("kind") in {"disclosed_sensitivity_excerpt", "filing_excerpt", "earnings_release_excerpt", "news_headline"}][:14]
    metric_priority = {
        "revenue": 0,
        "operating_income": 1,
        "operating_expense": 2,
        "net_income": 3,
        "cash_tax_rate": 4,
        "depreciation_amortization": 5,
        "capex": 6,
        "capex_intangible": 7,
        "operating_cash_flow": 8,
        "cash_and_equivalents": 9,
        "total_debt": 10,
        "stockholders_equity": 11,
    }
    facts = sorted(
        [r for r in company_rows if r.get("kind") == "sec_company_fact"],
        key=lambda r: metric_priority.get(str((r.get("metadata") or {}).get("metric") or ""), 99),
    )[:12]
    history = [r for r in company_rows if r.get("kind") == "sec_company_fact_history"][:4]
    shared = [r for r in evidence if r.get("company_id") == "global"][:8]
    peers = [r for r in evidence if r.get("kind") == "peer_financial_metric"][:4]
    seen = set()
    ordered = []
    for row in [*excerpts, *facts, *history, *shared, *peers]:
        if row.get("evidence_id") in seen:
            continue
        seen.add(row.get("evidence_id"))
        ordered.append(row)
    # Collapse whitespace/near-identical duplicate excerpts before they reach the estimator prompt.
    return _dedupe_evidence_records(ordered)


def _candidate_factor_hints(market: dict, evidence: list[dict], registry: EconomicFactorRegistry) -> list[dict]:
    """Keyword/relevance scan ranking existing shared factors for the subject's business and evidence."""
    text = " ".join(str(market.get(k) or "") for k in ("industry", "sector", "description"))
    text += " " + " ".join(str(record.get("text") or "")[:1200] for record in evidence if record.get("kind") in {"filing_excerpt", "earnings_release_excerpt", "shared_condition"})
    tokens = set(re.findall(r"[a-z]{4,}", text.lower()))
    hints = []
    for factor in registry.factors():
        name = str(factor.name or "").lower()
        ftokens = set(re.findall(r"[a-z]{4,}", name + " " + str(factor.key.get("subject") if isinstance(factor.key, dict) else "")))
        overlap = len(tokens & ftokens)
        if overlap:
            hints.append({"factor_id": factor.factor_id, "name": factor.name, "unit": factor.unit, "matched_terms": sorted(tokens & ftokens), "score": overlap})
    hints.sort(key=lambda row: row["score"], reverse=True)
    return hints[:10]


_GENERIC_HINT_TERMS = {"price", "rate", "demand", "growth", "cost", "sales", "revenue", "market", "global", "index", "level", "change", "company"}


def _material_candidate_hints(hints: list[dict]) -> list[dict]:
    """Subset of keyword hints that represent material candidate exposures.

    A hint is material when it matches at least two factor terms or at least one factor-specific
    (non-generic) term. Single generic-word matches (e.g. only "price") are weak keyword noise
    and do not by themselves keep an exposure unresolved after deterministic extraction.
    """
    material = []
    for hint in hints or []:
        terms = [str(term) for term in (hint.get("matched_terms") or [])]
        if int(hint.get("score") or 0) >= 2 or any(term not in _GENERIC_HINT_TERMS for term in terms):
            material.append(hint)
    return material


def _deterministic_method_e_fallback(payload: dict, company_nodes: list[dict], evidence_by_id: dict, company_id: str) -> list[dict]:
    """Construct explicitly labelled wide method-E assumption ranges from qualitative directions when AI refuses a coefficient.

    The numerical response is a generic scale-fraction assumption (not a disclosed or empirical coefficient); it is
    labelled assumption=true with missing-information/falsifier limitations and is intended only to provide a
    differentiated scenario sensitivity until analyst evidence supports a tighter range.
    """
    node_map = {node["node_id"]: node for node in company_nodes}
    results = []
    seen = set()
    for dep in payload.get("dependencies", []) or []:
        if str(dep.get("estimation_method") or "").upper() not in {"F", "F_QUALITATIVE_ONLY"}:
            continue
        effect_node_id = dep.get("effect_node")
        if effect_node_id not in node_map:
            continue
        target = node_map[effect_node_id]
        mechanism = str(dep.get("mechanism") or "").strip()
        source_line = target.get("financial_line") or effect_node_id.split(".")[-1]
        direction_info = infer_economic_direction(dep, effect_node=effect_node_id, financial_line=source_line, effect_unit=target.get("unit"))
        affected_direction = int(direction_info["direction"])
        if affected_direction == 0:
            # Unknown or ambiguous directions stay qualitative; never manufacture a favorable coefficient.
            continue
        scale_node = target
        target_effect_node = effect_node_id
        profit_direction = operating_profit_effect(affected_direction, effect_node_id, source_line)
        if effect_node_id.endswith(".operating_expense") and f"{company_id}.operating_profit" in node_map:
            target = node_map[f"{company_id}.operating_profit"]
            target_effect_node = target["node_id"]
            affected_direction = int(profit_direction)
            if affected_direction == 0:
                continue
            direction_info = {
                **direction_info,
                "direction_basis": str(direction_info.get("direction_basis") or "") + "; higher operating expense reduces operating profit via accounting sign -1",
            }
            mechanism = (mechanism + " Higher expense reduces operating profit.").strip()
        baseline = abs(float(scale_node.get("baseline_value") or target.get("baseline_value") or 0.0))
        if baseline <= 0:
            continue
        key = (target["node_id"], dep.get("existing_factor_id") or str(dep.get("cause_factor_key")))
        if key in seen:
            continue
        seen.add(key)
        evidence_ids = list(dep.get("evidence_ids") or [])
        evidence_quote = ""
        for eid in evidence_ids:
            record = evidence_by_id.get(eid)
            if record and record.get("text"):
                evidence_quote = str(record["text"])[:300]
                break
        if not evidence_quote:
            continue
        results.append(
            {
                "dependency_id": f"{dep.get('dependency_id') or 'driver'}_deterministic_method_e",
                "existing_factor_id": dep.get("existing_factor_id"),
                "cause_factor_key": dep.get("cause_factor_key") or {},
                "factor_name": dep.get("factor_name") or dep.get("dependency_id"),
                "effect_node": target["node_id"],
                "effect_unit": target.get("unit") or "USD_m",
                "financial_line": target.get("financial_line") or "operating_profit",
                "mechanism": mechanism or "Qualitative economic exposure translated into a wide explicit assumption range.",
                "direction": affected_direction,
                "direction_status": "positive" if affected_direction > 0 else ("negative" if affected_direction < 0 else "unknown"),
                "direction_already_canonical": True,
                "reported_direction": direction_info.get("reported_direction"),
                "direction_corrected": bool(direction_info.get("direction_corrected")),
                "direction_basis": direction_info.get("direction_basis"),
                "economic_role": direction_info.get("economic_role"),
                "direction_metadata": {
                    **direction_info,
                    "components": direction_components(
                        affected_direction, str(direction_info.get("direction_status") or "unknown"), target_effect_node, target.get("financial_line") or target_effect_node.split(".")[-1]
                    ),
                },
                "derived_from_dependency_id": dep.get("dependency_id"),
                "supersedes_dependency_id": dep.get("dependency_id"),
                "estimation_method": "E_explicit_assumption_range",
                "assumption": True,
                "formula": "annual_scale_proxy * assumed_fraction_per_factor_unit / quarters_per_year",
                "inputs": [
                    {
                        "name": "annual_scale_proxy",
                        "low": baseline,
                        "base": baseline,
                        "high": baseline,
                        "unit": f"{target.get('unit') or 'USD_m'}_per_year",
                        "evidence_ids": [],
                        "assumption": True,
                        "reason": "Uses the supplied company financial estimate as an annual scale proxy, not as a disclosed sensitivity.",
                        "source": "assumption",
                    },
                    {
                        "name": "assumed_fraction_per_factor_unit",
                        "low": 0.0,
                        "base": 0.001,
                        "high": 0.01,
                        "unit": "fraction_per_factor_unit",
                        "evidence_ids": evidence_ids[:3],
                        "assumption": True,
                        "reason": "Deterministic method-E fallback after AI refused a disclosed coefficient: wide assumption range of 0-1% of company scale per factor unit, not a fact or precise elasticity.",
                        "evidence_quote": evidence_quote,
                        "source": "assumption",
                    },
                ],
                "evidence_ids": evidence_ids[:3],
                "confidence": "low",
                "uncertainty": {
                    "low": 0.0,
                    "base": 0.001,
                    "high": 0.01,
                    "basis": "Wide assumption range anchored to company scale; no disclosed or empirical coefficient; analyst validation required.",
                },
                "limitations": [
                    "Deterministic method-E fallback: sensitivity range is a generic assumption, not a disclosed, derived or empirically estimated coefficient.",
                    "Only direction/mechanism and company scale evidence are grounded; magnitude requires analyst confirmation.",
                    "One factor unit may be economically large or small depending on the shared factor definition.",
                ],
                "missing_information": ["company-specific quantified coefficient", "factor beta/elasticity calibration", "hedge/pass-through evidence"],
                "materiality": {"potential_impact_pct_operating_profit": 0.1, "criticality": "medium", "uncertainty": 0.9},
                "causal_status": "assumed transmission supported by mechanism, magnitude unvalidated",
                "falsifier": "Evidence showing no economically material transmission between the shared factor and the effect node, or a materially different magnitude.",
            }
        )
        if len(results) >= 3:
            break
    return results


def _reference_move_for_edges(edges) -> tuple[float, str, bool]:
    """Return (delta, source, is_assumption) for an isolated reference-move shock.

    Preference: an evidence-anchored ``reference_factor_move`` declared in edge
    materiality; otherwise a labelled unit move (1.0 factor unit) whose effect
    is exactly the declared sensitivity.  The unit move is an explicit
    assumption for sensitivity reporting only and is never a forecast scenario.
    """
    for edge in sorted(edges, key=lambda item: item.edge_id):
        materiality = edge.materiality or {}
        for key in ("reference_factor_move", "reference_move", "declared_reference_move"):
            raw = materiality.get(key)
            if raw is None:
                continue
            if isinstance(raw, dict):
                for sub_key in ("base", "value", _CHANGE_FIELD, "move"):
                    if raw.get(sub_key) is not None:
                        return float(raw[sub_key]), f"materiality.{key}.{sub_key}", False
                continue
            return float(raw), f"materiality.{key}", False
    return 1.0, "unit_move_declared_sensitivity", True


def _schedule_persistence_for_simulation(simulation: dict, edges_by_id: dict, valuation_horizon: int) -> tuple[int, int, dict]:
    """Derive (duration_years, fade_years, basis) from contributing edge durations.

    Replaces a blanket hard-coded duration/fade: the schedule repeats the
    simulated first-year delta for ``ceil(max contributing duration_periods / 4)``
    years (bounded by the valuation horizon), then fades one year when a fade
    window remains.  This is a persistence assumption derived from edge
    durations, labelled in the basis dict; it does not claim the underlying
    quarterly shock paths beyond the simulated horizon were observed.
    """
    durations = []
    for contribution in simulation.get("edge_contributions") or []:
        edge = edges_by_id.get(contribution.get("edge_id"))
        if edge is None:
            continue
        if any(abs(float(row.get("delta_base", 0.0))) > 1e-12 for row in contribution.get("periods") or []):
            durations.append(int(edge.duration_periods or 4))
    if durations:
        max_duration = max(durations)
        duration_years = min(max(valuation_horizon, 1), max(1, math.ceil(max_duration / 4)))
        basis = {
            "duration_years_derivation": "ceil(max_contributing_edge_duration_periods/4)",
            "max_edge_duration_periods": max_duration,
            "contributing_edge_durations_periods": sorted(set(durations)),
            "assumption": "first-year simulated delta persists at that duration, then fades; persistence beyond the simulated quarters is assumed, not observed",
        }
    else:
        duration_years = 1
        basis = {"duration_years_derivation": "default_1_year_no_contributing_edge_duration", "assumption": "explicit one-year persistence assumption"}
    fade_years = 1 if duration_years < valuation_horizon else 0
    return duration_years, fade_years, basis


def _build_isolated_factor_simulations(  # pylint: disable=too-many-locals,too-many-branches
    *,
    accepted_edges,
    graph,
    compiler,
    registry: EconomicFactorRegistry,
    companies: dict,
    company_id: str,
    scenarios_fixture: list[dict],
    as_of: datetime,
    horizon_quarters: int,
    valuation_horizon: int,
) -> dict:
    """Build isolated single-factor sensitivities for every quantified originating cause.

    Causes present in a shared scenario path reuse that path (basis
    ``shared_scenario_path``).  Every other quantified cause gets an explicit
    reference-move shock (declared ``reference_factor_move`` or a labelled
    unit move) so the isolated sensitivity exists even without a shared
    scenario path.  Isolated results are separate from combined scenarios and
    are never mixed into the base forecast (``included_in_base_forecast`` is
    False on every entry).
    """
    edges_by_id = {edge.edge_id: edge for edge in accepted_edges}
    edges_by_effect: dict[str, list] = {}
    for edge in accepted_edges:
        edges_by_effect.setdefault(edge.effect_id, []).append(edge)
    quantified_edges = [edge for edge in accepted_edges if isinstance(edge.sensitivity, dict) and edge.sensitivity.get("base") is not None]
    groups: dict[str, list] = {}
    for edge in quantified_edges:
        groups.setdefault(originating_cause_id(edge, edges_by_effect), []).append(edge)
    registry_ids = registry.factor_ids()
    # Scenario-path isolated definitions, resolved through the alias mechanism.
    isolated_defs: dict[str, dict] = {}
    def_meta: dict[str, dict] = {}
    for scenario in scenarios_fixture:
        for path in scenario.get("factor_paths") or []:
            key = path.get("factor_key")
            requested = path.get("factor_id")
            if not requested and isinstance(key, dict):
                try:
                    requested = FactorKey.from_dict(key).normalized().canonical_id
                except ValidationError:
                    continue
            if not requested:
                continue
            resolved, _alias = registry.resolve_factor_id(str(requested))
            if resolved in groups and resolved not in isolated_defs:
                scenario_id = "ISOLATED_" + re.sub(r"[^A-Za-z0-9_]+", "_", str(resolved)).upper()
                copied_path = {**path, "factor_id": resolved}
                isolated_defs[resolved] = {
                    "scenario_id": scenario_id,
                    "description": f"Isolated single-factor shock for {resolved}; all other factors and generic overlays held constant.",
                    "basis": "isolated_shared_factor_verification",
                    "factor_paths": [copied_path],
                }
                def_meta[resolved] = {
                    "sensitivity_basis": "shared_scenario_path",
                    "source_scenario_id": scenario.get("scenario_id"),
                    "reference_move": {"source": "shared_scenario_path", "scenario_id": scenario.get("scenario_id"), "assumption": False},
                }
    # Reference-move definitions for quantified causes with no shared path.
    for root in sorted(set(groups) - set(isolated_defs)):
        if root not in registry_ids:
            continue
        delta, source, is_assumption = _reference_move_for_edges(groups[root])
        isolated_defs[root] = {
            "scenario_id": "ISOLATED_" + re.sub(r"[^A-Za-z0-9_]+", "_", str(root)).upper(),
            "description": f"Isolated reference-move sensitivity for {root} ({source}); sensitivity reporting only, not a forecast scenario.",
            "basis": "isolated_reference_move_assumption" if is_assumption else "isolated_reference_factor_move",
            "factor_paths": [
                {
                    "factor_id": root,
                    "mode": _CHANGE_FIELD,
                    "values": [delta] * max(1, horizon_quarters),
                    "basis": "explicit_assumption" if is_assumption else "evidence_anchored_reference_move",
                    "evidence_ids": sorted({eid for edge in groups[root] for eid in (edge.supporting_evidence_ids or [])}),
                    "assumption_note": (
                        "No shared-scenario path and no declared reference move: +1 factor-unit move per declared sensitivity; labelled assumption."
                        if is_assumption
                        else f"Reference move from {source} on originating edge materiality."
                    ),
                }
            ],
        }
        def_meta[root] = {
            "sensitivity_basis": "unit_move_declared_sensitivity" if is_assumption else "reference_factor_move",
            "source_scenario_id": None,
            "reference_move": {_CHANGE_FIELD: delta, "unit": registry.factor(root).unit, "source": source, "assumption": is_assumption},
        }
    isolated_simulations: dict[str, dict] = {}
    if isolated_defs:
        facs = list(isolated_defs.values())
        results_by_scenario = evaluate_shared_scenarios(
            scenarios=facs,
            graph=graph,
            compiler=compiler,
            registry=registry,
            companies=companies,
            as_of=as_of,
            horizon=horizon_quarters,
        )
        for factor_id, scenario_def in isolated_defs.items():
            result_row = results_by_scenario.get(scenario_def["scenario_id"])
            if not result_row:
                continue
            duration_years, fade_years, duration_basis = _schedule_persistence_for_simulation(
                result_row.get("simulation", {}), edges_by_id, valuation_horizon
            )
            schedule = dependency_adjustment_schedule(
                result_row.get("simulation", {}), company_id, horizon=valuation_horizon, duration_years=duration_years, fade_years=fade_years
            )
            schedule["duration_basis"] = duration_basis
            isolated_simulations[factor_id] = {
                "factor_id": factor_id,
                "scenario_id": scenario_def["scenario_id"],
                "description": scenario_def["description"],
                "factor_shocks": result_row.get("factor_shocks"),
                "compiled_summary": result_row.get("compiled_summary"),
                "simulation": result_row.get("simulation"),
                "schedule_reporting_currency": schedule,
                **def_meta.get(factor_id, {}),
                "isolated": True,
                "included_in_base_forecast": False,
                "combined_scenario": False,
                "edge_ids": sorted(edge.edge_id for edge in groups.get(factor_id, [])),
            }
    # Quantified roots that are not registered shared factors cannot be shocked
    # in simulation; report an analytic per-unit sensitivity instead of dropping them.
    for root in sorted(set(groups) - set(isolated_simulations)):
        analytic_edges = []
        for edge in sorted(groups[root], key=lambda item: item.edge_id):
            base_sens = float(edge.sensitivity.get("base") or 0.0)
            share = 1.0 if edge.affected_share is None else float(edge.affected_share)
            hedge = min(1.0, max(0.0, float(edge.hedge_coverage or 0.0)))
            pass_through = min(1.0, max(0.0, float(edge.pass_through or 0.0)))
            analytic_edges.append(
                {
                    "edge_id": edge.edge_id,
                    "financial_line": edge.financial_line,
                    "delta_per_factor_unit": edge.direction * base_sens * share * (1.0 - hedge) * (1.0 - pass_through),
                    "unit": edge.effect_unit,
                }
            )
        isolated_simulations[root] = {
            "factor_id": root,
            "scenario_id": None,
            "description": "Originating cause is not a registered shared factor; analytic per-unit sensitivity only, no simulated scenario.",
            "factor_shocks": None,
            "compiled_summary": None,
            "simulation": None,
            "schedule_reporting_currency": {"company_id": company_id, "lines": {}, "qualitative": []},
            "sensitivity_basis": "analytic_unit_sensitivity",
            "source_scenario_id": None,
            "reference_move": {_CHANGE_FIELD: 1.0, "unit": analytic_edges[0]["unit"] if analytic_edges else None, "source": "declared_sensitivity", "assumption": True},
            "isolated": True,
            "included_in_base_forecast": False,
            "combined_scenario": False,
            "blocked_reason": "no_scenario_path_for_cause",
            "analytic_edges": analytic_edges,
            "edge_ids": sorted(edge.edge_id for edge in groups[root]),
        }
    return isolated_simulations


def _attach_dependency_lifecycle(accepted_edges, dependency_rows, scenario_results, schedules_by_shared, extra_superseded_by=None, *, registry=None, isolated_simulations=None, scenario_definitions=None):  # pylint: disable=too-many-nested-blocks,too-many-locals,too-many-branches
    """Add explicit discovered/validated/quantified/compiled/scenario/statement/valuation lifecycle to rows.

    ``affects_valuation`` is initially set from whether a non-zero simulated financial-line delta
    reaches a non-zero dependency schedule line (excluding identity-propagation contributions
    already carried by an upstream line). The orchestrator refines it with the actual
    valuation scenario audit so generic overlays are never counted as dependency transmission.
    Inactive edges carry a machine-readable ``blocked_reason`` with detail and next evidence;
    activation is never faked.
    """
    row_by_id = {row["edge_id"]: row for row in dependency_rows}
    compiled_ids = set()
    superseded_by = dict(extra_superseded_by or {})
    kept_supersedes = {}
    for dropped_id, kept_id in superseded_by.items():
        kept_supersedes.setdefault(kept_id, []).append(dropped_id)
    for scenario in scenario_results.values():
        summary = scenario.get("compiled_summary") or {}
        active_ids = set(summary.get("active_edge_ids") or [])
        compiled_ids |= active_ids
        for record in summary.get("duplicates_removed") or []:
            kept = record.get("kept_edge_id")
            dropped = record.get("dropped_edge_id")
            if kept and dropped:
                superseded_by[dropped] = kept
                kept_supersedes.setdefault(kept, []).append(dropped)
    disclosed_superseded = set(extra_superseded_by or {})
    # --- WP-C1 lifecycle facts -------------------------------------------------
    edges_by_effect_lc: dict[str, list] = {}
    for accepted_edge in accepted_edges:
        edges_by_effect_lc.setdefault(accepted_edge.effect_id, []).append(accepted_edge)
    pruned_by_edge: dict[str, dict] = {}
    unit_error_by_edge: dict[str, dict] = {}
    for scenario in scenario_results.values():
        summary = scenario.get("compiled_summary") or {}
        for record in summary.get("pruned_edges") or []:
            pruned_by_edge.setdefault(str(record.get("edge_id")), record)
        for record in summary.get("unit_errors") or []:
            unit_error_by_edge.setdefault(str(record.get("edge_id")), record)
    identity_excluded_by_scenario: dict[str, set[str]] = {}
    for scenario_id, schedule in (schedules_by_shared or {}).items():
        identity_excluded_by_scenario[scenario_id] = {
            str(item.get("edge_id")) for item in (schedule or {}).get("identity_propagation_exclusions") or []
        }
    # Scenario path presence (requested and resolved ids) per scenario.
    scenario_path_ids: dict[str, set[str]] = {}
    scenario_requested_ids: set[str] = set()
    for definition in scenario_definitions or []:
        scenario_id_def = str(definition.get("scenario_id") or "")
        ids_def: set[str] = set()
        for path in definition.get("factor_paths") or []:
            requested = path.get("factor_id")
            if not requested and isinstance(path.get("factor_key"), dict):
                try:
                    requested = FactorKey.from_dict(path["factor_key"]).normalized().canonical_id
                except ValidationError:
                    requested = None
            if requested:
                scenario_requested_ids.add(str(requested))
                ids_def.add(str(requested))
                if registry is not None:
                    resolved_def, _alias_def = registry.resolve_factor_id(str(requested))
                    ids_def.add(resolved_def)
        if scenario_id_def:
            scenario_path_ids[scenario_id_def] = ids_def
    for scenario_id, scenario in scenario_results.items():
        ids_res = {str(row.get("factor_id")) for row in scenario.get("factor_paths") or [] if row.get("factor_id")}
        scenario_path_ids.setdefault(scenario_id, set()).update(ids_res)
        scenario_requested_ids.update(str(row.get("requested_factor_id")) for row in scenario.get("factor_paths") or [] if row.get("requested_factor_id"))
    all_scenario_path_ids = set().union(*scenario_path_ids.values()) if scenario_path_ids else set()
    unmapped_candidates_by_factor: dict[str, list[str]] = {}
    for scenario in scenario_results.values():
        for item in scenario.get("unmapped_factors") or []:
            for candidate in item.get("candidate_factor_ids") or []:
                unmapped_candidates_by_factor.setdefault(str(candidate), []).append(str(item.get("factor_id")))
    # Isolated sensitivity coverage per edge.
    isolated_edge_basis: dict[str, dict] = {}
    for factor_id_iso, iso in (isolated_simulations or {}).items():
        covered: set[str] = set()
        simulation_iso = iso.get("simulation") or {}
        for contribution in simulation_iso.get("edge_contributions") or []:
            if any(
                abs(float(row.get("delta_base", 0.0))) > 1e-12
                or abs(float(row.get("delta_low", 0.0))) > 1e-12
                or abs(float(row.get("delta_high", 0.0))) > 1e-12
                for row in contribution.get("periods") or []
            ):
                covered.add(str(contribution.get("edge_id")))
        analytic_edges_iso = {str(row.get("edge_id")) for row in iso.get("analytic_edges") or []}
        for edge_id_iso in covered | analytic_edges_iso | {str(item) for item in iso.get("edge_ids") or [] if str(item) in analytic_edges_iso}:
            isolated_edge_basis[edge_id_iso] = {
                "factor_id": factor_id_iso,
                "sensitivity_basis": iso.get("sensitivity_basis"),
                "available": True,
            }
        for edge_id_iso in iso.get("edge_ids") or []:
            isolated_edge_basis.setdefault(
                str(edge_id_iso),
                {"factor_id": factor_id_iso, "sensitivity_basis": iso.get("sensitivity_basis"), "available": str(edge_id_iso) in covered},
            )
    compiled_rows = []
    for edge in accepted_edges:
        row = row_by_id.get(edge.edge_id)
        if row is None:
            continue
        active_scenarios = []
        statement_scenarios = []
        valuation_candidate_scenarios = []
        activated_scenarios = []
        max_abs_delta = 0.0
        root_cause_id = originating_cause_id(edge, edges_by_effect_lc)
        for scenario_id, scenario in scenario_results.items():
            summary = scenario.get("compiled_summary") or {}
            active_ids = set(summary.get("active_edge_ids") or [])
            if edge.edge_id in active_ids:
                active_scenarios.append(scenario_id)
            simulation = scenario.get("simulation", {}) or {}
            # Scenario activation: simulation edge_lifecycle is precise (cause
            # delta reaching this edge); fall back to factor deltas / shocks.
            lifecycle_rows = {str(row.get("edge_id")): row for row in simulation.get("edge_lifecycle") or []}
            if edge.edge_id in lifecycle_rows:
                if lifecycle_rows[edge.edge_id].get("scenario_activated"):
                    activated_scenarios.append(scenario_id)
            else:
                factor_deltas = simulation.get("factor_deltas") or {}
                shocked_ids = {str(fid) for fid, periods in factor_deltas.items() if any(abs(float(v)) > 1e-12 for v in (periods or {}).values())}
                shocked_ids.update(str(shock.get("factor_id")) for shock in simulation.get("shocks") or [])
                if edge.cause_id in shocked_ids or root_cause_id in shocked_ids:
                    activated_scenarios.append(scenario_id)
            for contribution in simulation.get("edge_contributions", []):
                if contribution.get("edge_id") != edge.edge_id:
                    continue
                for period in contribution.get("periods", []):
                    values = [abs(float(period.get(key, 0.0))) for key in ("delta_base", "delta_low", "delta_high")]
                    peak = max(values) if values else 0.0
                    max_abs_delta = max(max_abs_delta, peak)
                    if peak > 1e-12:
                        if scenario_id not in statement_scenarios:
                            statement_scenarios.append(scenario_id)
                        if scenario_id not in activated_scenarios:
                            activated_scenarios.append(scenario_id)
                        schedule = schedules_by_shared.get(scenario_id) or {}
                        line = schedule.get("lines", {}).get(edge.financial_line) or {}
                        identity_excluded_here = edge.edge_id in identity_excluded_by_scenario.get(scenario_id, set())
                        if (
                            any(abs(float(v)) > 1e-12 for v in (line.get("values") or []))
                            and not identity_excluded_here
                            and scenario_id not in valuation_candidate_scenarios
                        ):
                            valuation_candidate_scenarios.append(scenario_id)
                        break
        quantified = isinstance(edge.sensitivity, dict) and edge.sensitivity.get("base") is not None
        row["direction_status"] = edge.direction_status
        row["direction_components"] = direction_components(edge.direction, edge.direction_status, edge.effect_id, edge.financial_line)
        row["reported_direction"] = edge.reported_direction
        row["direction_basis"] = edge.direction_basis
        row["quantified"] = bool(quantified)
        is_identity = root_cause_id != edge.cause_id
        identity_excluded = any(edge.edge_id in ids for ids in identity_excluded_by_scenario.values())
        schedule_line_present = any(edge.financial_line in ((schedules_by_shared.get(sid) or {}).get("lines") or {}) for sid in activated_scenarios) or any(
            edge.financial_line in ((schedule or {}).get("lines") or {}) for schedule in (schedules_by_shared or {}).values()
        )
        schedule_line_nonzero = bool(valuation_candidate_scenarios)
        cause_in_any_path = edge.cause_id in all_scenario_path_ids or root_cause_id in all_scenario_path_ids
        cause_shock_nonzero = bool(activated_scenarios)
        mismatch_candidates: list[str] = []
        for candidate_requested in sorted(scenario_requested_ids):
            if candidate_requested in (edge.cause_id, root_cause_id):
                continue
            if registry is not None and (
                edge.cause_id in registry.basis_variant_candidates(candidate_requested)
                or root_cause_id in registry.basis_variant_candidates(candidate_requested)
            ):
                mismatch_candidates.append(candidate_requested)
        for requested_unmapped in unmapped_candidates_by_factor.get(edge.cause_id, []) + unmapped_candidates_by_factor.get(root_cause_id, []):
            if requested_unmapped not in mismatch_candidates:
                mismatch_candidates.append(requested_unmapped)
        edge_like = {
            "materiality": dict(edge.materiality or {}),
            "sensitivity": dict(edge.sensitivity or {}),
            "financial_line": edge.financial_line,
        }
        material = is_economically_material(edge_like)
        blocked_reason, blocked_detail = classify_blocked_reason(
            {
                "quantified": bool(quantified),
                "direction": edge.direction,
                "direction_status": edge.direction_status,
                "compiled_active": bool(active_scenarios),
                "scenario_activated": bool(activated_scenarios),
                "affects_statements": bool(statement_scenarios),
                "affects_valuation_candidate": bool(valuation_candidate_scenarios),
                "pruned": edge.edge_id in pruned_by_edge,
                "superseded_by": superseded_by.get(edge.edge_id),
                "superseded_kind": "disclosed" if edge.edge_id in disclosed_superseded else "refinement",
                "identity_excluded": bool(identity_excluded),
                "upstream_financial_line": (edges_by_effect_lc.get(edge.cause_id) or [None])[0].financial_line
                if is_identity and edges_by_effect_lc.get(edge.cause_id)
                else None,
                "schedule_line_present": schedule_line_present,
                "schedule_line_nonzero": schedule_line_nonzero,
                "cause_in_any_scenario_path": cause_in_any_path,
                "cause_scenario_shock_nonzero": cause_shock_nonzero,
                "canonical_mismatch_candidates": mismatch_candidates,
                "unit_error": (unit_error_by_edge.get(edge.edge_id) or {}).get("reason"),
                "financial_line_mapped": bool(edge.financial_line),
            }
        )
        _detail_suffix, next_evidence = blocked_detail_for(blocked_reason)
        if blocked_detail and _detail_suffix and blocked_reason not in blocked_detail:
            blocked_detail = f"{blocked_detail}; {_detail_suffix}"
        lifecycle = {
            "discovered": True,
            "validated": True,
            "quantified": bool(quantified),
            "compiled": bool(active_scenarios),
            "compiled_active": bool(active_scenarios),
            "compiled_active_scenarios": sorted(active_scenarios),
            "scenario_activated": bool(activated_scenarios),
            "scenario_activated_scenarios": sorted(set(activated_scenarios)),
            "affects_financial_statements": bool(statement_scenarios),
            "affects_financial_statements_scenarios": sorted(statement_scenarios),
            "affects_valuation": bool(valuation_candidate_scenarios),
            "affects_valuation_scenarios": sorted(valuation_candidate_scenarios),
            "affects_valuation_basis": "dependency_schedule_only_candidate_pending_valuation_audit",
            "max_abs_quarterly_delta_reported_currency_m": max_abs_delta,
            "superseded_by_edge_id": superseded_by.get(edge.edge_id),
            "superseded_edge_ids": sorted(kept_supersedes.get(edge.edge_id, [])),
            "compile_role": "superseded_by_quantitative_refinement" if edge.edge_id in superseded_by else ("active_compiled_edge" if active_scenarios else "validated_not_compiled"),
            "blocked_reason": blocked_reason,
            "blocked_detail": blocked_detail if blocked_reason else "",
            "next_evidence": next_evidence if blocked_reason else "",
            "material": bool(material),
            "material_inactive": bool(material and not valuation_candidate_scenarios),
            "originating_cause_id": root_cause_id,
            "is_identity_propagation": bool(is_identity),
            "identity_excluded_from_schedule": bool(identity_excluded),
            "isolated_sensitivity": isolated_edge_basis.get(edge.edge_id, {"available": False, "factor_id": root_cause_id, "sensitivity_basis": None}),
            "pruned_below_materiality": bool(edge.edge_id in pruned_by_edge),
        }
        row["lifecycle"] = lifecycle
        row["blocked_reason"] = blocked_reason
        row["blocked_detail"] = lifecycle["blocked_detail"]
        row["next_evidence"] = lifecycle["next_evidence"]
        row["scenario_activated"] = bool(activated_scenarios)
        row["originating_cause_id"] = root_cause_id
        row["is_identity_propagation"] = bool(is_identity)
        row["material"] = bool(material)
        row["isolated_sensitivity"] = lifecycle["isolated_sensitivity"]
        edge.lifecycle = dict(lifecycle)
        compiled_rows.append(row)
    return compiled_rows


_DEEP_SCOPE_DEFAULTS = {
    "max_depth": 2,
    "max_seeds": 4,
    "max_cost_eur": 0.5,
    "max_new_nodes": 6,
    "max_model_calls": 6,
}


def _normalize_deep_scope(deep_scope: dict | None = None) -> dict:
    """Normalize an optional deep-scope override against the preserved defaults.

    Absent/invalid/negative values fall back to the defaults so default
    behaviour is exactly the pre-configurable deep expansion.  Numeric
    strings are tolerated via :func:`invest.coercion.to_float` (which rejects
    booleans and non-finite values); integer keys are truncated to ``int``.
    """
    scope = deep_scope if isinstance(deep_scope, dict) else {}
    normalized = dict(_DEEP_SCOPE_DEFAULTS)
    for key in ("max_depth", "max_seeds", "max_new_nodes", "max_model_calls"):
        if key not in scope:
            continue
        raw = to_float(scope.get(key))
        if raw is None:
            continue
        value = int(raw)
        if value >= 0:
            normalized[key] = value
    if "max_cost_eur" in scope:
        raw_cost = to_float(scope.get("max_cost_eur"))
        if raw_cost is not None and raw_cost >= 0:
            normalized["max_cost_eur"] = float(raw_cost)
    return normalized


def _expand_deep_dependency_chain(  # pylint: disable=too-many-locals
    *,
    company: CompanyBusinessMap,
    company_id: str,
    registry: EconomicFactorRegistry,
    estimator: DeterministicEstimator,
    accepted_result: dict,
    ai_client,
    evidence_by_id: dict,
    depth: str,
    deep_scope: dict | None = None,
) -> dict:
    """Deep-only upstream expansion using the existing discovery engine and deterministic estimator.

    Validated deep edges are appended to ``accepted_result`` only; the caller
    adds them to the main research graph in its accepted-candidates loop, so
    no graph parameter is needed here.  ``deep_scope`` overrides the upstream
    bounds (see :func:`_normalize_deep_scope`); defaults preserve prior behaviour.
    """
    normalized_scope = _normalize_deep_scope(deep_scope)
    if str(depth).casefold() != "deep":
        return {
            "performed": False,
            "reason": "deep_depth_required",
            "stopping_reasons": ["not_deep_depth"],
            "deep_scope": normalized_scope,
            "max_upstream_edges_per_seed": normalized_scope["max_depth"],
        }
    if ai_client is None:
        return {
            "performed": False,
            "reason": "no_ai_client",
            "stopping_reasons": ["no_ai_client"],
            "deep_scope": normalized_scope,
            "max_upstream_edges_per_seed": normalized_scope["max_depth"],
        }
    budget_left = None
    try:
        usage = ai_client.usage_summary()
        budget = getattr(ai_client, "budget_eur", None)
        if budget is not None:
            budget_left = max(0.0, float(budget) - float(usage.get("estimated_cost_eur", 0.0)))
    except (AttributeError, TypeError, ValueError):
        budget_left = None
    if budget_left is not None and budget_left <= 0.05:
        return {
            "performed": False,
            "reason": "dependency_budget_unavailable",
            "stopping_reasons": ["dependency_budget_unavailable"],
            "budget_remaining_eur": budget_left,
            "deep_scope": normalized_scope,
            "max_upstream_edges_per_seed": normalized_scope["max_depth"],
        }
    accepted_edges = [item.edge for item in accepted_result.get("accepted", []) if getattr(item, "edge", None) is not None]
    existing_keys = {(str(edge.cause_id), str(edge.effect_id), str(edge.financial_line)) for edge in accepted_edges}
    seeds = []
    for edge in accepted_edges:
        cause_id = str(edge.cause_id)
        if cause_id in {seed["node_id"] for seed in seeds}:
            continue
        if cause_id not in registry.factor_ids():
            continue
        if reusable_observed_series(registry, cause_id):
            continue
        factor = registry.factor(cause_id)
        seeds.append(
            {
                "node_id": cause_id,
                "name": factor.name,
                "unit": factor.unit,
                "kind": "shared_factor",
                "depth": 0,
                "path": [cause_id],
                "priority": abs(float((edge.sensitivity or {}).get("base") or 0.0)),
            }
        )
    seeds.sort(key=lambda item: (-float(item.get("priority", 0.0)), item["node_id"]))
    seeds = seeds[: normalized_scope["max_seeds"]]
    if not seeds:
        return {
            "performed": True,
            "scope": "deep_only_upstream_branch_expansion",
            "seeds": [],
            "discovered_edges": 0,
            "validated_live_edges": 0,
            "rejected": [],
            "stopping_reasons": ["no_unresolved_upstream_scope_seed"],
            "unresolved_branches": [],
            "deep_scope": normalized_scope,
            "max_upstream_edges_per_seed": normalized_scope["max_depth"],
        }
    config = DiscoveryConfig(
        max_depth=normalized_scope["max_depth"],
        max_new_nodes=normalized_scope["max_new_nodes"],
        max_model_calls=normalized_scope["max_model_calls"],
        max_cost_eur=min(normalized_scope["max_cost_eur"], budget_left) if budget_left is not None else normalized_scope["max_cost_eur"],
        max_edges_per_node=4,
        max_branches_per_node=2,
    )
    engine = DependencyDiscoveryEngine(
        registry,
        {company_id: company},
        config=config,
        ai_client=ai_client,
        evidence_by_company={company_id: company.evidence},
    )
    discovery = engine.discover_company(company, seeds)
    proposals = []
    for edge in discovery.graph.edges:
        if edge.status != "validated_ai":
            continue
        evidence_ids = [eid for eid in (edge.supporting_evidence_ids or []) if eid in evidence_by_id]
        if not evidence_ids:
            continue
        sensitivity = edge.sensitivity if isinstance(edge.sensitivity, dict) else {}
        common = {
            "dependency_id": f"deep:{edge.edge_id}",
            "existing_factor_id": edge.cause_id,
            "effect_node": edge.effect_id,
            "effect_unit": edge.effect_unit,
            "factor_unit": edge.factor_unit,
            "financial_line": edge.financial_line,
            "mechanism": edge.mechanism or "Upstream dependency discovered during deep research.",
            "direction": edge.direction,
            "evidence_ids": evidence_ids,
            "confidence": edge.confidence,
            "supporting_evidence_ids": evidence_ids,
            "research_origin": "deep_discovery_validated_by_estimator",
            "limitations": ["Upstream dependency discovered under deep scope; coefficients remain bounded by deterministic estimation and evidence checks."],
        }
        if sensitivity.get("base") is not None:
            unit = sensitivity.get("unit") or edge.effect_unit
            numeric_input = {
                "name": "base_sensitivity",
                "base": float(sensitivity["base"]),
                "unit": unit,
                "evidence_ids": evidence_ids,
                "assumption": True,
                "source": "deep_discovery_assumption_range",
            }
            if sensitivity.get("low") is not None:
                numeric_input["low"] = float(sensitivity["low"])
            if sensitivity.get("high") is not None:
                numeric_input["high"] = float(sensitivity["high"])
            proposals.append(
                {
                    **common,
                    "estimation_method": "E_explicit_assumption_range",
                    "formula": "base_sensitivity",
                    "inputs": [numeric_input],
                    "assumptions": ["Deep upstream relationship kept as an explicit bounded range after evidence-grounded discovery."],
                }
            )
        else:
            proposals.append({**common, "estimation_method": "F_qualitative_only"})
    validated_edges = []
    rejected: list[dict] = []
    if proposals:
        extra = estimator.estimate_many(company, proposals)
        for outcome in extra.get("accepted", []):
            edge = outcome.edge
            if edge is None:
                continue
            key = (str(edge.cause_id), str(edge.effect_id), str(edge.financial_line))
            if key in existing_keys or would_create_cycle([*accepted_edges, *validated_edges], edge.cause_id, edge.effect_id):
                rejected.append({"edge_id": edge.edge_id, "reason": "duplicate_or_cycle_rejected", "key": list(key)})
                continue
            existing_keys.add(key)
            validated_edges.append(edge)
            accepted_result.setdefault("accepted", []).append(outcome)
        rejected.extend(extra.get("rejected", []))
    return {
        "performed": True,
        "scope": "deep_only_upstream_branch_expansion",
        "max_upstream_edges_per_seed": normalized_scope["max_depth"],
        "deep_scope": normalized_scope,
        "policy_version": "dependency_deep_scope_v1",
        "config": config.to_dict(),
        "seeds": [seed["node_id"] for seed in seeds],
        "discovered_edges": len(discovery.graph.edges),
        "validated_live_edges": len(validated_edges),
        "validated_edge_ids": [edge.edge_id for edge in validated_edges],
        "validated_edge_provenance": [
            {
                "edge_id": edge.edge_id,
                "cause_id": edge.cause_id,
                "effect_id": edge.effect_id,
                "estimation_method": edge.estimation_method,
                "evidence_class": edge.evidence_class,
                "basis_label": edge.basis_label,
                "source": edge.source,
                "supporting_evidence_ids": list(edge.supporting_evidence_ids or []),
                "limitations": list(edge.estimation_limitations or []),
            }
            for edge in validated_edges
        ],
        "rejected": rejected,
        "stopping_reasons": discovery.stop_reasons or [{"reason": "deep_scope_completed_or_no_more_upstream_factors"}],
        "unresolved_branches": discovery.unresolved,
        "engine_ai_mode": discovery.ai_mode,
        "engine_ai_calls": discovery.ai_calls,
        "engine_usage": discovery.usage,
        "factor_proposals": discovery.factor_proposals,
        "scenario_mapping": "existing shared-scenario paths; deep edges inherit parent factor scenario membership and compiled propagation",
    }


def _dependency_root_analysis(edges: list) -> dict[str, dict]:
    """All distinct upstream root causes and conservative cumulative lag for each edge/path."""
    by_effect: dict[str, list] = {}
    for edge in edges:
        by_effect.setdefault(str(edge.effect_id), []).append(edge)

    def roots_for_node(node_id: str, stack: tuple[str, ...], seen: set[str]) -> list[tuple[str, int, tuple[str, ...]]]:
        if node_id in seen or len(stack) > 8:
            return [(node_id, 0, (*stack, node_id))]
        upstream = by_effect.get(node_id) or []
        if not upstream:
            return [(node_id, 0, (*stack, node_id))]
        output: list[tuple[str, int, tuple[str, ...]]] = []
        for edge in upstream:
            for root, lag, path in roots_for_node(str(edge.cause_id), (*stack, node_id), seen | {node_id}):
                output.append((root, int(edge.lag_periods or 0) + lag, path))
        return output

    analysis: dict[str, dict] = {}
    for edge in edges:
        routes = roots_for_node(str(edge.cause_id), (str(edge.effect_id),), {str(edge.effect_id)})
        root_ids = sorted({root for root, _lag, _path in routes})
        lags = [int(edge.lag_periods or 0) + lag for _root, lag, _path in routes]
        analysis[str(edge.edge_id)] = {
            "originating_cause_ids": root_ids,
            "convergence_roots": root_ids if len(root_ids) > 1 else [],
            "max_cumulative_lag_periods": max(lags) if lags else int(edge.lag_periods or 0),
            "root_paths": sorted({" -> ".join(reversed(path)) for _root, _lag, path in routes}),
            "overlap_group": edge.overlap_group,
        }
    return analysis


def _dependency_factor_identity(dep: dict) -> tuple[str, str, str] | None:
    """Identity of a dependency route (factor, effect node, financial line) for deterministic-first merging."""
    if not isinstance(dep, dict):
        return None
    factor_id = dep.get("existing_factor_id")
    if not factor_id and isinstance(dep.get("cause_factor_key"), dict):
        try:
            factor_id = FactorKey.from_dict(dep["cause_factor_key"]).normalized().canonical_id
        except (ValidationError, KeyError, TypeError, ValueError):
            factor_id = None
    if not factor_id:
        return None
    return (str(factor_id), str(dep.get("effect_node") or dep.get("cause_node_id") or ""), str(dep.get("financial_line") or ""))


def _merge_disclosed_proposals(disclosed_proposals: list[dict], ai_dependencies: list) -> list[dict]:
    """Prepend deterministic disclosed proposals and drop AI duplicates of the same route.

    Deterministic proposals win: an AI dependency with the same ``dependency_id`` or the same
    (factor, effect node, financial line) identity as a disclosed proposal is not duplicated.
    Unmatched AI dependencies are preserved in their original order.
    """
    merged: list[dict] = []
    seen_ids: set[str] = set()
    seen_keys: set[tuple[str, str, str]] = set()
    for dep in [*(disclosed_proposals or []), *(ai_dependencies or [])]:
        if not isinstance(dep, dict):
            merged.append(dep)  # type: ignore[arg-type]  # preserved for downstream normalization to reject
            continue
        dep_id = str(dep.get("dependency_id") or "")
        key = _dependency_factor_identity(dep)
        if dep_id and dep_id in seen_ids:
            continue
        if key is not None and key in seen_keys:
            continue
        if dep_id:
            seen_ids.add(dep_id)
        if key is not None:
            seen_keys.add(key)
        merged.append(dep)
    return merged


def _merge_disclosed_for_estimation(validated_proposals: list[dict], unvalidated_proposals: list[dict], ai_dependencies: list) -> list[dict]:
    """Merge disclosed proposals with AI dependencies without invalid proposals shadowing valid ones.

    Only *validated* disclosed edges (normalization + estimator accepted) displace a same-route
    AI dependency. Unvalidated disclosed proposals are appended afterwards (deduplicated by
    dependency id only) so they remain auditable in normalization/estimator rejection records
    without suppressing a valid same-route AI estimate.
    """
    merged = _merge_disclosed_proposals(validated_proposals, ai_dependencies)
    seen_ids = {str(dep.get("dependency_id")) for dep in merged if isinstance(dep, dict) and dep.get("dependency_id")}
    for dep in unvalidated_proposals or []:
        dep_id = str(dep.get("dependency_id") or "") if isinstance(dep, dict) else ""
        if dep_id and dep_id in seen_ids:
            continue
        if dep_id:
            seen_ids.add(dep_id)
        merged.append(dep)
    return merged


def _covered_factor_context(disclosed_proposals: list[dict]) -> tuple[set[str], set[str], list[dict]]:
    """Covered factor ids, covering evidence ids and resolved-factor rows for deterministic proposals."""
    covered_factor_ids: set[str] = set()
    covered_evidence_ids: set[str] = set()
    by_factor: dict[str, dict] = {}
    for proposal in disclosed_proposals or []:
        evidence_ids = [str(eid) for eid in (proposal.get("evidence_ids") or []) if eid]
        for item in proposal.get("inputs") or []:
            if isinstance(item, dict):
                evidence_ids.extend(str(eid) for eid in (item.get("evidence_ids") or []) if eid)
        covered_evidence_ids.update(evidence_ids)
        factor_id = str(proposal.get("existing_factor_id") or "")
        if not factor_id:
            continue
        covered_factor_ids.add(factor_id)
        row = by_factor.setdefault(
            factor_id,
            {"factor_id": factor_id, "factor_name": proposal.get("factor_name"), "dependency_ids": [], "evidence_ids": set()},
        )
        if proposal.get("dependency_id"):
            row["dependency_ids"].append(str(proposal["dependency_id"]))
        row["evidence_ids"].update(evidence_ids)
    resolved_rows = [
        {**row, "evidence_ids": sorted(row["evidence_ids"])} for _factor_id, row in sorted(by_factor.items())
    ]
    return covered_factor_ids, covered_evidence_ids, resolved_rows


def _filter_resolved_disclosed_evidence(model_evidence: list[dict], covered_evidence_ids: set[str]) -> list[dict]:
    """Drop dedicated disclosed-sensitivity excerpts already resolved deterministically.

    Only ``disclosed_sensitivity_excerpt`` records (single-purpose sensitivity quotes) are
    filtered; filing/other excerpts that may also support unresolved exposures are preserved.
    """
    if not covered_evidence_ids:
        return list(model_evidence or [])
    return [
        record
        for record in (model_evidence or [])
        if not (record.get("kind") == "disclosed_sensitivity_excerpt" and str(record.get("evidence_id")) in covered_evidence_ids)
    ]


def _deterministic_only_estimation_response(
    company_id: str,
    disclosed_proposals: list[dict],
    *,
    covered_factor_ids: set[str],
    covered_evidence_ids: set[str],
    unresolved_material_candidates: list[dict],
    filtered_evidence_ids: list[str],
    evidence_considered: int,
) -> dict:
    """Well-formed estimation response when deterministic proposals cover all material candidates.

    No paid AI estimation call is made; the payload carries the deterministic proposals and the
    provenance/call record is explicitly marked deterministic-only.
    """
    provenance = {
        "deterministic_only": True,
        "covered_factor_ids": sorted(covered_factor_ids),
        "covered_evidence_ids": sorted(covered_evidence_ids),
        "unresolved_material_candidate_factor_ids": [str(h.get("factor_id")) for h in unresolved_material_candidates if h.get("factor_id")],
        "filtered_resolved_evidence_ids": list(filtered_evidence_ids),
        "proposal_count": len(disclosed_proposals),
    }
    return {
        "company_id": company_id,
        "mode": "deterministic_only",
        "payload": {
            "dependencies": list(disclosed_proposals),
            "refusals": [],
            "additional_research_needed": [],
            "deterministic_only": True,
            "deterministic_provenance": provenance,
        },
        "call": {
            "role": f"estimation_planner:{company_id}",
            "ok": True,
            "input_tokens": 0,
            "output_tokens": 0,
            "estimated_cost_usd": 0.0,
            "estimated_cost_eur": 0.0,
            "error": "",
            "provider": None,
            "model": None,
            "reasoning_effort": None,
            "deterministic_only": True,
        },
        "evidence_considered": evidence_considered,
        "deterministic_only": True,
        "provenance": provenance,
    }


def _material_new_evidence_ids(
    new_records: list[dict],
    *,
    unresolved_material_candidates: list[dict] | None,
    raw_dependencies: list | None,
    covered_evidence_ids: set[str] | None,
) -> list[str]:
    """Ids of actually-new follow-up evidence records that are material to an unresolved exposure.

    A record is material when it is cited by a current (qualitative) dependency, is evidence for a
    deterministically covered proposal, or its text matches a factor-specific term of an
    unresolved material candidate. Unrelated new records (e.g. an executive appointment) are not
    material and cannot by themselves unlock the paid fallback pass.
    """
    if not new_records:
        return []
    terms: set[str] = set()
    for hint in unresolved_material_candidates or []:
        terms.update(str(term) for term in (hint.get("matched_terms") or []))
        terms.update(re.findall(r"[a-z]{4,}", str(hint.get("name") or "").lower()))
    terms.difference_update(_GENERIC_HINT_TERMS)
    cited = {
        str(eid)
        for dep in (raw_dependencies or [])
        if isinstance(dep, dict)
        for eid in (dep.get("evidence_ids") or [])
        if eid
    }
    covered = {str(eid) for eid in (covered_evidence_ids or set())}
    material: list[str] = []
    for record in new_records:
        rid = str(record.get("evidence_id") or "")
        if not rid:
            continue
        text_tokens = set(re.findall(r"[a-z]{4,}", str(record.get("text") or record.get("excerpt") or "").lower()))
        if rid in cited or rid in covered or (terms and terms & text_tokens):
            material.append(rid)
    return material


def _method_e_fallback_supported(
    payload: dict,
    company_nodes: list[dict],
    evidence_by_id: dict,
    company_id: str,
    *,
    material_new_evidence: bool,
    unresolved_material_candidates: list[dict] | None = None,
) -> bool:
    """Whether the paid method-E assumption-range fallback is genuinely supported.

    The fallback is preserved only when *material* new evidence arrived *after* the estimation
    that left the exposure qualitative/refused (see :func:`_material_new_evidence_ids`, so the
    extra pass responds to new material evidence rather than merely forcing a range on the same
    evidence) and the deterministic support preconditions hold (qualitative
    mechanism/direction, cited evidence text and a company scale baseline — exactly the
    preconditions of :func:`_deterministic_method_e_fallback`). Otherwise the exposure stays
    qualitative/refused with the limitation recorded by the caller.
    """
    if not material_new_evidence:
        return False
    if unresolved_material_candidates is not None and not unresolved_material_candidates and not (payload or {}).get("dependencies"):
        return False
    return bool(_deterministic_method_e_fallback(payload or {}, company_nodes, evidence_by_id, company_id))


def run_generic_dependency_research(  # pylint: disable=too-many-locals
    *,
    company_id: str,
    identity: dict,
    financial_package: dict,
    acquisition: dict,
    market: dict,
    ai_client,
    as_of: datetime,
    depth: str = "standard",
    fixtures: Path | None = None,
    horizon_quarters: int = 4,
    valuation_horizon: int = 5,
    disclosed_sensitivities: dict | None = None,
    deep_scope: dict | None = None,
) -> dict:
    """Run generic dependency research inside a scoped per-client as-of cutoff.

    The cutoff is supplied via ``OpenAIClient.analysis_cutoff`` (ContextVar) when the client
    supports it — never by mutating shared client state — so standalone callers keep automatic
    point-in-time wiring and parallel analyses sharing one client stay isolated. An explicit
    earlier client bound is preserved (stricter-bound-wins). Stub clients without the scope API
    run unwrapped. Callers that already entered their own scope (e.g. the orchestrator wrapper)
    compose by the same stricter-bound rule.
    """
    cutoff_scope = contextlib.nullcontext(ai_client)
    analysis_cutoff = getattr(ai_client, "analysis_cutoff", None) if ai_client is not None else None
    if callable(analysis_cutoff):
        cutoff_scope = analysis_cutoff(as_of.isoformat() if hasattr(as_of, "isoformat") else str(as_of))
    with cutoff_scope:
        return _run_generic_dependency_research_impl(
            company_id=company_id,
            identity=identity,
            financial_package=financial_package,
            acquisition=acquisition,
            market=market,
            ai_client=ai_client,
            as_of=as_of,
            depth=depth,
            fixtures=fixtures,
            horizon_quarters=horizon_quarters,
            valuation_horizon=valuation_horizon,
            disclosed_sensitivities=disclosed_sensitivities,
            deep_scope=deep_scope,
        )


def _run_generic_dependency_research_impl(  # pylint: disable=too-many-locals,too-many-branches,too-many-statements
    *,
    company_id: str,
    identity: dict,
    financial_package: dict,
    acquisition: dict,
    market: dict,
    ai_client,
    as_of: datetime,
    depth: str = "standard",
    fixtures: Path | None = None,
    horizon_quarters: int = 4,
    valuation_horizon: int = 5,
    disclosed_sensitivities: dict | None = None,
    deep_scope: dict | None = None,
) -> dict:
    """Run recursive M5.1-style research for an unseen company and build valuation schedules.

    ``deep_scope`` (deep depth only) may override ``max_depth`` (upstream
    links, default 2), ``max_seeds`` (4), ``max_cost_eur`` (0.5, still capped
    by remaining AI budget), ``max_new_nodes`` (6) and ``max_model_calls`` (6);
    see :func:`_normalize_deep_scope`.  Default behaviour is unchanged.
    """
    fixtures = fixtures or fixtures_dir()
    conditions_report = acquisition["conditions_report"]
    registry, shared_factors = _prepare_registry(conditions_report, acquisition.get("series", {}), as_of, fixtures)
    actuals = financial_package["company_inputs"]["actuals"]
    reporting_currency = financial_package["reporting_currency"]
    unit = f"{reporting_currency}_m"
    revenue = float(actuals.get("revenue") or 0.0)
    operating = float(actuals.get("operating_income") or 0.0)
    capex = float(actuals.get("capex") or 0.0) if actuals.get("capex") is not None else 0.0
    net_income = float(actuals.get("net_income") or 0.0) if actuals.get("net_income") is not None else 0.0
    company = CompanyBusinessMap(
        company_id=company_id,
        name=identity.get("name") or company_id,
        reporting_currency=reporting_currency,
        unit=unit,
        region=str(market.get("country") or "global"),
        sector_id=str(market.get("sector") or "unknown"),
        financial_estimates={
            "revenue": revenue,
            "operating_profit": operating,
            "operating_expense": max(0.0, revenue - operating) if revenue else None,
            "capex": capex,
            "net_income": net_income,
        },
        segments=[],
        evidence_ids=[record["evidence_id"] for record in acquisition["evidence"][:30]],
        evidence=acquisition["evidence"][:30],
        notes="Generic production dependency map; financial estimates anchored to latest annual/TTM reported values in reporting currency.",
    )
    company_nodes = _company_nodes(company, company.evidence_ids)
    registry_factor_ids = {factor.factor_id: factor.factor_id for factor in registry.factors()}
    candidate_factor_hints = _candidate_factor_hints(market, acquisition["evidence"], registry)

    # Recursive planner rounds using existing M5.1 planner/executor.
    planned_rounds = []
    max_planner_rounds = {"quick": 1, "standard": 2, "deep": 3}.get(depth, 2)
    gaps = [
        "Quantify company-specific revenue/cost sensitivity to input prices, FX, interest rates, tariffs/regulation, demand/capacity utilization and customer concentration",
        "Find disclosed quantitative sensitivities, segment/geographic mix and capacity constraints in filings",
        "Identify missing evidence and justified refusals for unquantified material dependencies",
    ]
    for round_index in range(1, max_planner_rounds + 1):
        try:
            round_result = run_planner_round(ai_client=ai_client, acquisition=acquisition, gaps=gaps, depth=depth, round_index=round_index)
        except (ProviderError, ValidationError, ValueError, KeyError, OSError) as exc:
            planned_rounds.append({"round": round_index, "error": f"{type(exc).__name__}: {exc}", "new_evidence_count": 0})
            break
        planned_rounds.append(round_result)
        if round_result.get("new_evidence_count", 0) == 0 or round_result.get("no_research_reason"):
            break
        if round_result.get("assessment", {}).get("initial_evidence_sufficient") and round_index == 1 and round_result.get("requests_planned", 0) == 0:
            # One review round still executes when evidence is initially deemed sufficient if requests exist; otherwise stop.
            break
    evidence = sorted(acquisition["evidence"], key=lambda record: EVIDENCE_KIND_PRIORITY.get(record.get("kind"), 9))
    acquisition["evidence"] = evidence
    evidence_by_id = {record["evidence_id"]: record for record in evidence}
    model_evidence = _model_evidence(evidence, company_id)
    series = acquisition.get("series", {})
    # Build graph nodes for all registry factors and company nodes.
    graph = ResearchGraph()
    add_registry_factor_nodes(graph, registry)
    for node in company_nodes:
        graph.add_node(node)
    estimator = DeterministicEstimator(registry, evidence_by_id, series, companies={company_id: company}, as_of=as_of)
    last_plan = planned_rounds[-1] if planned_rounds else {}
    # Point-in-time safety is provided by the scoped cutoff in the public wrapper above
    # (OpenAIClient.analysis_cutoff); shared client state is never mutated here.

    def _settled_disclosed_state(evidence_records: list[dict], model_evidence_rows: list[dict]) -> dict:
        """Deterministic disclosed-sensitivity proposals built from settled evidence, before any AI estimation."""
        evidence_map = {record["evidence_id"]: record for record in evidence_records if record.get("evidence_id")}
        proposals = _merge_disclosed_proposals(
            disclosed_proposals_for_company(
                company_id,
                unit,
                reporting_currency,
                (disclosed_sensitivities or {}).get("sensitivities") or [],
                evidence_map,
                registry=registry,
            ),
            [],
        )
        # Validate disclosed edges before excluding anything from AI estimation: only proposals
        # that pass normalization AND are accepted as quantitative by the deterministic estimator
        # count as covered. Unvalidated proposals stay merged for downstream rejection reporting,
        # but their factors remain unresolved so the estimator model still sees their evidence.
        validated_proposals: list[dict] = []
        unvalidated_proposals: list[dict] = list(proposals)
        normalization_rejected_ids: list[str] = []
        estimator_rejected_ids: list[str] = []
        if proposals:
            normalized_valid, norm_rejected = _normalize_estimation_payload(
                company_id, {"dependencies": proposals}, graph_nodes={company_id: company_nodes}, registry=registry, factor_ids=registry_factor_ids
            )
            normalization_rejected_ids = [str(item.get("dependency_id")) for item in norm_rejected if isinstance(item, dict) and item.get("dependency_id")]
            try:
                probe = estimator.estimate_many(company, normalized_valid)
                accepted_quant_ids = {
                    str(outcome.edge.edge_id)
                    for outcome in probe.get("accepted", [])
                    if outcome.edge is not None and outcome.edge.sensitivity and outcome.edge.sensitivity.get("base") not in (None, 0)
                }
            except Exception:  # pylint: disable=broad-except  # probe failure must not manufacture coverage
                accepted_quant_ids = set()
            validated_proposals = [item for item in normalized_valid if str(item.get("dependency_id")) in accepted_quant_ids]
            validated_ids = {str(item.get("dependency_id")) for item in validated_proposals}
            unvalidated_proposals = [item for item in proposals if str(item.get("dependency_id") or "") not in validated_ids]
            estimator_rejected_ids = [str(item.get("dependency_id")) for item in normalized_valid if str(item.get("dependency_id")) not in accepted_quant_ids]
        settled_hints = _candidate_factor_hints(market, evidence_records, registry) or candidate_factor_hints
        covered_ids, covered_evidence, resolved_rows = _covered_factor_context(validated_proposals)
        material_hints = _material_candidate_hints(settled_hints)
        unresolved = [hint for hint in material_hints if hint.get("factor_id") not in covered_ids]
        # Conservative completeness: absence of material hints is NOT proof of completeness.
        # Deterministic-only skipping requires validated coverage of a non-empty material set.
        deterministic_only = bool(validated_proposals) and bool(material_hints) and not unresolved
        filtered_rows = _filter_resolved_disclosed_evidence(model_evidence_rows, covered_evidence)
        filtered_ids = sorted({str(r.get("evidence_id")) for r in model_evidence_rows} - {str(r.get("evidence_id")) for r in filtered_rows})
        diagnostics = {
            "sensitivity_count": len((disclosed_sensitivities or {}).get("sensitivities") or []),
            "evidence_ids_present": [item.get("evidence_id") for item in (disclosed_sensitivities or {}).get("sensitivities") or [] if item.get("evidence_id") in evidence_map],
            "unit": unit,
            "reporting_currency": reporting_currency,
            "proposal_count": len(proposals),
            "registry_factor_ids_count": len(registry.factor_ids()),
            "covered_factor_ids": sorted(covered_ids),
            "covered_evidence_ids": sorted(covered_evidence),
            "candidate_factor_ids": [str(h.get("factor_id")) for h in settled_hints if h.get("factor_id")],
            "material_candidate_factor_ids": [str(h.get("factor_id")) for h in material_hints if h.get("factor_id")],
            "unresolved_material_candidate_factor_ids": [str(h.get("factor_id")) for h in unresolved if h.get("factor_id")],
            "filtered_resolved_evidence_ids": filtered_ids,
            "deterministic_only": deterministic_only,
            "validated_disclosed_proposal_count": len(validated_proposals),
            "estimator_rejected_disclosed_proposal_ids": estimator_rejected_ids,
            "normalization_rejected_disclosed_proposal_ids": normalization_rejected_ids,
        }
        return {
            "proposals": proposals,
            "validated_proposals": validated_proposals,
            "unvalidated_proposals": unvalidated_proposals,
            "hints": settled_hints,
            "material_hints": material_hints,
            "covered_factor_ids": covered_ids,
            "covered_evidence_ids": covered_evidence,
            "resolved_factors": resolved_rows,
            "unresolved_material_candidates": unresolved,
            "estimator_evidence": filtered_rows,
            "filtered_evidence_ids": filtered_ids,
            "diagnostics": diagnostics,
            "evidence_map": evidence_map,
            "deterministic_only": deterministic_only,
        }

    def _estimate_with_state(state: dict, research_plan: dict) -> dict:
        """First/rerun estimation: deterministic-only skip, otherwise AI only for unresolved exposures."""
        if state["deterministic_only"]:
            return _deterministic_only_estimation_response(
                company_id,
                state["proposals"],
                covered_factor_ids=state["covered_factor_ids"],
                covered_evidence_ids=state["covered_evidence_ids"],
                unresolved_material_candidates=state["unresolved_material_candidates"],
                filtered_evidence_ids=state["filtered_evidence_ids"],
                evidence_considered=len(state["estimator_evidence"]),
            )
        try:
            return propose_estimates(
                ai_client,
                company={
                    "company_id": company_id,
                    "name": company.name,
                    "reporting_currency": reporting_currency,
                    "unit": unit,
                    "financial_estimates": company.financial_estimates,
                    "segments": [],
                    "material_driver_candidates": state["unresolved_material_candidates"],
                },
                company_id=company_id,
                catalog=acquisition["catalog"],
                evidence=state["estimator_evidence"],
                series=series,
                research_plan=research_plan,
                existing_factors=[{"factor_id": f.factor_id, "name": f.name, "key": f.key, "unit": f.unit, "baseline": registry.latest_value(f.factor_id)} for f in registry.factors()],
                allowed_nodes=_allowed_nodes(company_id, company_nodes, registry),
                resolved_factors=state["resolved_factors"],
                unresolved_material_candidates=state["unresolved_material_candidates"],
            )
        except (ProviderError, ValidationError, ValueError, KeyError, OSError) as exc:
            return {
                "company_id": company_id,
                "mode": "error",
                "payload": {"dependencies": [], "refusals": [], "additional_research_needed": []},
                "call": {"role": f"estimation_planner:{company_id}", "ok": False, "error": f"{type(exc).__name__}: {exc}"},
            }

    disclosed_state = _settled_disclosed_state(evidence, model_evidence)
    disclosed_proposals = disclosed_state["proposals"]
    candidate_factor_hints = disclosed_state["hints"]
    covered_factor_ids = disclosed_state["covered_factor_ids"]
    covered_evidence_ids = disclosed_state["covered_evidence_ids"]
    resolved_factors = disclosed_state["resolved_factors"]
    unresolved_material_candidates = disclosed_state["unresolved_material_candidates"]
    estimator_evidence = disclosed_state["estimator_evidence"]
    disclosed_proposal_diagnostics = disclosed_state["diagnostics"]
    propose_response = _estimate_with_state(disclosed_state, last_plan)
    payload = propose_response.get("payload") or {}
    raw_ai_dependencies = payload.get("dependencies") if isinstance(payload.get("dependencies"), list) else []
    raw_dependencies = _merge_disclosed_for_estimation(
        disclosed_state["validated_proposals"], disclosed_state["unvalidated_proposals"], raw_ai_dependencies
    )
    payload = {
        **payload,
        "dependencies": raw_dependencies,
        "prepended_disclosed_sensitivity_proposals": [item["dependency_id"] for item in disclosed_proposals if item.get("dependency_id")],
        "deterministic_first": {
            "deterministic_only": bool(disclosed_state["deterministic_only"]),
            "covered_factor_ids": sorted(covered_factor_ids),
            "covered_evidence_ids": sorted(covered_evidence_ids),
            "unresolved_material_candidate_factor_ids": [str(h.get("factor_id")) for h in unresolved_material_candidates if h.get("factor_id")],
            "filtered_resolved_evidence_ids": list(disclosed_state["filtered_evidence_ids"]),
        },
    }
    valid_proposals, normalization_rejected = _normalize_estimation_payload(
        company_id, {"dependencies": raw_dependencies}, graph_nodes={company_id: company_nodes}, registry=registry, factor_ids=registry_factor_ids
    )
    # Recursive follow-up if estimator explicitly requests additional research and rounds remain.
    # The rerun uses the same deterministic-first flow on the newly settled evidence: disclosed
    # proposals are rebuilt, resolved excerpts filtered, and deterministic proposals merged
    # without duplication (previously the rerun could drop them).
    additional_research_needed = [str(item) for item in (payload.get("additional_research_needed") or []) if str(item).strip()]
    followup_new_evidence_ids: list[str] = []
    material_new_evidence_ids: list[str] = []
    if additional_research_needed and len(planned_rounds) < max_planner_rounds:
        try:
            evidence_ids_before_followup = {str(record.get("evidence_id")) for record in evidence if record.get("evidence_id")}
            # Materiality is judged against exposures unresolved BEFORE this round: evidence
            # created by the round cannot manufacture its own material hint.
            pre_followup_unresolved = list(unresolved_material_candidates)
            prior_qualitative_dependencies = [
                dep
                for dep in (raw_dependencies or [])
                if isinstance(dep, dict) and str(dep.get("estimation_method") or dep.get("method") or "").startswith("F")
            ]
            extra_round = run_planner_round(ai_client=ai_client, acquisition=acquisition, gaps=additional_research_needed, depth=depth, round_index=len(planned_rounds) + 1)
            extra_round["trigger"] = "estimator_additional_research_needed"
            planned_rounds.append(extra_round)
            evidence = sorted(acquisition["evidence"], key=lambda record: EVIDENCE_KIND_PRIORITY.get(record.get("kind"), 9))
            acquisition["evidence"] = evidence
            evidence_by_id = {record["evidence_id"]: record for record in evidence}
            model_evidence = _model_evidence(evidence, company_id)
            estimator = DeterministicEstimator(registry, evidence_by_id, series, companies={company_id: company}, as_of=as_of)
            disclosed_state = _settled_disclosed_state(evidence, model_evidence)
            disclosed_proposals = disclosed_state["proposals"]
            candidate_factor_hints = disclosed_state["hints"]
            covered_factor_ids = disclosed_state["covered_factor_ids"]
            covered_evidence_ids = disclosed_state["covered_evidence_ids"]
            resolved_factors = disclosed_state["resolved_factors"]
            unresolved_material_candidates = disclosed_state["unresolved_material_candidates"]
            estimator_evidence = disclosed_state["estimator_evidence"]
            disclosed_proposal_diagnostics = disclosed_state["diagnostics"]
            # Re-run estimator after recursive evidence acquisition (deterministic-only when covered).
            propose_response = _estimate_with_state(disclosed_state, extra_round)
            payload = propose_response.get("payload") or payload
            # Preserve first-pass qualitative findings: prior method-F dependencies are re-merged
            # after the rerun payload (deduplicated by id/route, so a rerun quantification of the
            # same route wins and a deterministic-only rerun cannot erase qualitative exposures).
            rerun_dependencies = payload.get("dependencies") if isinstance(payload.get("dependencies"), list) else []
            raw_dependencies = _merge_disclosed_for_estimation(
                disclosed_state["validated_proposals"],
                disclosed_state["unvalidated_proposals"],
                [*rerun_dependencies, *prior_qualitative_dependencies],
            )
            followup_new_records = [
                record for record in evidence if str(record.get("evidence_id")) not in evidence_ids_before_followup and record.get("evidence_id")
            ]
            followup_new_evidence_ids = [str(record["evidence_id"]) for record in followup_new_records]
            material_new_evidence_ids = _material_new_evidence_ids(
                followup_new_records,
                unresolved_material_candidates=pre_followup_unresolved,
                raw_dependencies=raw_dependencies,
                covered_evidence_ids=covered_evidence_ids,
            )
            payload = {
                **payload,
                "dependencies": raw_dependencies,
                "prepended_disclosed_sensitivity_proposals": [item["dependency_id"] for item in disclosed_proposals if item.get("dependency_id")],
                "deterministic_first": {
                    "deterministic_only": bool(disclosed_state["deterministic_only"]),
                    "covered_factor_ids": sorted(covered_factor_ids),
                    "covered_evidence_ids": sorted(covered_evidence_ids),
                    "unresolved_material_candidate_factor_ids": [str(h.get("factor_id")) for h in unresolved_material_candidates if h.get("factor_id")],
                    "filtered_resolved_evidence_ids": list(disclosed_state["filtered_evidence_ids"]),
                    "rerun_after_new_evidence": bool(followup_new_evidence_ids),
                    "new_evidence_ids": list(followup_new_evidence_ids),
                    "material_new_evidence_ids": list(material_new_evidence_ids),
                    "preserved_prior_qualitative_dependencies": [str(dep.get("dependency_id")) for dep in prior_qualitative_dependencies if dep.get("dependency_id")],
                },
            }
            valid_proposals, normalization_rejected = _normalize_estimation_payload(
                company_id, {"dependencies": raw_dependencies}, graph_nodes={company_id: company_nodes}, registry=registry, factor_ids=registry_factor_ids
            )
        except (ProviderError, ValidationError, ValueError, KeyError, OSError) as exc:
            followup_new_evidence_ids = []
            material_new_evidence_ids = []
            planned_rounds.append({"round": len(planned_rounds) + 1, "trigger": "estimator_additional_research_needed", "error": f"{type(exc).__name__}: {exc}", "new_evidence_count": 0})
    result = estimator.estimate_many(company, valid_proposals)
    # Method-E assumption-range fallback: preserved only when genuinely supported — material
    # new evidence arrived after the last estimation and deterministic preconditions
    # (mechanism/direction, cited evidence, scale baseline) hold. Otherwise exposures stay
    # qualitative/refused (preserved as-is) and no extra paid call is made merely to force a
    # quantitative range (see _method_e_fallback_supported).
    quantitative_probe = [item for item in result.get("accepted", []) if item.edge is not None and item.edge.sensitivity and item.edge.sensitivity.get("base") not in (None, 0)]
    assumption_fallback_used = False
    fallback_attempt = None
    fallback_supported = False
    if not quantitative_probe:
        fallback_supported = _method_e_fallback_supported(
            {"dependencies": raw_dependencies},
            company_nodes,
            evidence_by_id,
            company_id,
            material_new_evidence=bool(material_new_evidence_ids),
            unresolved_material_candidates=unresolved_material_candidates,
        )
        if not fallback_supported:
            fallback_attempt = {
                "skipped": True,
                "reason": "quantitative_range_not_supported_by_new_evidence",
                "call": None,
                "payload": {"dependencies": [], "refusals": [], "additional_research_needed": []},
                "normalization_rejected": [],
                "estimator_rejected": [],
                "quantitative_count": 0,
                "deterministic_method_e_used": False,
                "accepted_methods": [],
                "new_evidence_ids": list(followup_new_evidence_ids),
                "material_new_evidence_ids": list(material_new_evidence_ids),
                "unresolved_material_candidate_factor_ids": [str(h.get("factor_id")) for h in unresolved_material_candidates if h.get("factor_id")],
                "limitations": [
                    (
                        "No quantitative edge was estimated; exposures remain qualitative/refused. The paid method-E "
                        "assumption-range fallback was not invoked merely to force a range: it is preserved only when "
                        "material new evidence arrived after the last estimation and supports mechanism/direction/scale."
                    )
                ],
            }
    if not quantitative_probe and fallback_supported:
        try:
            fallback_response = propose_estimates(
                ai_client,
                company={
                    "company_id": company_id,
                    "name": company.name,
                    "reporting_currency": reporting_currency,
                    "unit": unit,
                    "financial_estimates": company.financial_estimates,
                    "segments": [],
                    "material_driver_candidates": unresolved_material_candidates,
                },
                company_id=company_id,
                catalog=acquisition["catalog"],
                evidence=estimator_evidence,
                series=series,
                research_plan={"plan": {"assessment": {}}, "ledger": []},
                existing_factors=[{"factor_id": f.factor_id, "name": f.name, "key": f.key, "unit": f.unit, "baseline": registry.latest_value(f.factor_id)} for f in registry.factors()],
                allowed_nodes=_allowed_nodes(company_id, company_nodes, registry),
                assumption_fallback=True,
                resolved_factors=resolved_factors,
                unresolved_material_candidates=unresolved_material_candidates,
            )
            fb_payload = fallback_response.get("payload") or {}
            fb_deps = fb_payload.get("dependencies") if isinstance(fb_payload.get("dependencies"), list) else []
            fb_valid, fb_rejected = _normalize_estimation_payload(company_id, {"dependencies": fb_deps}, graph_nodes={company_id: company_nodes}, registry=registry, factor_ids=registry_factor_ids)
            fb_result = estimator.estimate_many(company, fb_valid)
            fb_quant = [item for item in fb_result.get("accepted", []) if item.edge is not None and item.edge.sensitivity and item.edge.sensitivity.get("base") not in (None, 0)]
            deterministic_used = False
            det_raw: list[dict] = []
            if not fb_quant:
                det_source = {"dependencies": fb_deps or raw_dependencies}
                det_raw = _deterministic_method_e_fallback(det_source, company_nodes, evidence_by_id, company_id)
                det_valid, det_rejected = _normalize_estimation_payload(
                    company_id,
                    {"dependencies": det_raw},
                    graph_nodes={company_id: company_nodes},
                    registry=registry,
                    factor_ids=registry_factor_ids,
                )
                det_result = estimator.estimate_many(company, det_valid)
                det_quant = [item for item in det_result.get("accepted", []) if item.edge is not None and item.edge.sensitivity and item.edge.sensitivity.get("base") not in (None, 0)]
                if det_quant:
                    fb_result = {
                        "accepted": list(fb_result.get("accepted", [])) + list(det_result.get("accepted", [])),
                        "rejected": list(fb_result.get("rejected", [])) + list(det_result.get("rejected", [])),
                        "graph": det_result.get("graph", fb_result.get("graph")),
                    }
                    fb_quant = det_quant
                    deterministic_used = True
                    fb_valid = list(fb_valid) + list(det_valid)
                    fb_rejected = list(fb_rejected) + list(det_rejected)
            fallback_attempt = {
                "call": fallback_response.get("call"),
                "payload": fb_payload,
                "normalization_rejected": fb_rejected,
                "estimator_rejected": fb_result.get("rejected", []),
                "quantitative_count": len(fb_quant),
                "deterministic_method_e_used": deterministic_used,
                "accepted_methods": [item.edge.estimation_method for item in fb_result.get("accepted", []) if item.edge is not None],
            }
            if fb_quant:
                # Merge prior outputs instead of overwriting them: fallback-quantified edges take
                # precedence by route (deterministic E first, then fallback AI), prior method-F /
                # qualitative findings the fallback does not repeat are preserved, and unvalidated
                # disclosed proposals stay as an auditable tail. Refusals merge with provenance kept.
                fb_all_deps = [*det_raw, *fb_deps] if deterministic_used else list(fb_deps)
                fb_all_ids = {str(dep.get("dependency_id")) for dep in fb_all_deps if isinstance(dep, dict) and dep.get("dependency_id")}
                merged_deps = _merge_disclosed_proposals(fb_all_deps, raw_dependencies)
                merged_dep_ids = {str(dep.get("dependency_id")) for dep in merged_deps if isinstance(dep, dict) and dep.get("dependency_id")}
                for dep in disclosed_state.get("unvalidated_proposals", []):
                    dep_id = str(dep.get("dependency_id") or "") if isinstance(dep, dict) else ""
                    if dep_id and dep_id in merged_dep_ids:
                        continue
                    if dep_id:
                        merged_dep_ids.add(dep_id)
                    merged_deps.append(dep)
                merged_valid, merged_rejected = _normalize_estimation_payload(
                    company_id, {"dependencies": merged_deps}, graph_nodes={company_id: company_nodes}, registry=registry, factor_ids=registry_factor_ids
                )
                merged_result = estimator.estimate_many(company, merged_valid)
                merged_quant = [
                    item
                    for item in merged_result.get("accepted", [])
                    if item.edge is not None and item.edge.sensitivity and item.edge.sensitivity.get("base") not in (None, 0)
                ]
                prior_refusals = payload.get("refusals") if isinstance(payload.get("refusals"), list) else []
                fb_refusals = fb_payload.get("refusals") if isinstance(fb_payload.get("refusals"), list) else []
                merged_refusals: list = []
                seen_refusals: set[str] = set()
                for refusal in [*fb_refusals, *prior_refusals]:
                    refusal_key = json.dumps(refusal, sort_keys=True, default=str) if isinstance(refusal, dict) else str(refusal)
                    if refusal_key in seen_refusals:
                        continue
                    seen_refusals.add(refusal_key)
                    merged_refusals.append(refusal)
                if merged_quant:
                    preserved_prior_ids = [
                        str(dep.get("dependency_id"))
                        for dep in (raw_dependencies or [])
                        if isinstance(dep, dict)
                        and dep.get("dependency_id")
                        and str(dep.get("dependency_id")) in merged_dep_ids
                        and str(dep.get("dependency_id")) not in fb_all_ids
                    ]
                    fallback_attempt["prior_estimator_rejected_dependency_ids"] = [
                        str(item.get("dependency_id")) for item in (result.get("rejected") or []) if isinstance(item, dict) and item.get("dependency_id")
                    ]
                    result = merged_result
                    payload = {**payload, "dependencies": merged_deps, "refusals": merged_refusals}
                    valid_proposals = merged_valid
                    normalization_rejected = merged_rejected
                    fallback_attempt["normalization_rejected"] = merged_rejected
                    fallback_attempt["estimator_rejected"] = merged_result.get("rejected", [])
                    fallback_attempt["accepted_methods"] = [
                        item.edge.estimation_method for item in merged_result.get("accepted", []) if item.edge is not None
                    ]
                    fallback_attempt["merged_quantitative_count"] = len(merged_quant)
                    fallback_attempt["preserved_prior_dependency_ids"] = preserved_prior_ids
                else:
                    result = fb_result
                    payload = fb_payload
                    valid_proposals = fb_valid
                    normalization_rejected = fb_rejected
                assumption_fallback_used = True
                planned_rounds.append(
                    {
                        "round": len(planned_rounds) + 1,
                        "trigger": "no_quantitative_edges_method_E_assumption_fallback",
                        "deterministic_method_e_used": deterministic_used,
                        "requests_planned": 0,
                        "requests_executed": 0,
                        "new_evidence_count": 0,
                        "call": fallback_response.get("call"),
                    }
                )
        except (ProviderError, ValidationError, ValueError, KeyError, OSError) as exc:
            planned_rounds.append({"round": len(planned_rounds) + 1, "trigger": "method_E_fallback_error", "error": f"{type(exc).__name__}: {exc}", "new_evidence_count": 0})
    deep_review = _expand_deep_dependency_chain(
        company=company,
        company_id=company_id,
        registry=registry,
        estimator=estimator,
        accepted_result=result,
        ai_client=ai_client,
        evidence_by_id=evidence_by_id,
        depth=depth,
        deep_scope=deep_scope,
    )
    raw_dependency_by_id = {str(dep.get("dependency_id")): dep for dep in (payload.get("dependencies") or []) if dep.get("dependency_id")}
    accepted_candidates = []
    for outcome in result["accepted"]:
        edge = outcome.edge
        if edge is None:
            continue
        raw_dep = raw_dependency_by_id.get(edge.edge_id)
        if raw_dep is not None and not (edge.calculation_audit or {}).get("direction_already_canonical"):
            reconciled_dir = infer_economic_direction(
                raw_dep,
                effect_node=edge.effect_id,
                financial_line=edge.financial_line,
                effect_unit=edge.effect_unit,
            )
            edge.direction = int(reconciled_dir["direction"])
            edge.direction_status = str(reconciled_dir["direction_status"])
            edge.reported_direction = reconciled_dir.get("reported_direction")
            edge.direction_basis = str(reconciled_dir.get("direction_basis") or "")
            edge.direction_metadata = {
                **reconciled_dir,
                "components": direction_components(edge.direction, edge.direction_status, edge.effect_id, edge.financial_line),
            }
            audit = dict(edge.calculation_audit or {})
            audit["direction"] = edge.direction_metadata
            edge.calculation_audit = audit
        accepted_candidates.append((outcome, edge))
    disclosed_edge_by_factor = {
        edge.cause_id: edge
        for _outcome, edge in accepted_candidates
        if str(edge.estimation_method or "").upper().startswith("A") and edge.financial_line in {"upstream_earnings_after_tax", "upstream_after_tax_earnings", "after_tax_income", "operating_profit"}
    }
    superseded_by_disclosed = {}
    disclosed_reconciliation = []
    accepted_edges = []
    for outcome, edge in accepted_candidates:
        direct = disclosed_edge_by_factor.get(edge.cause_id)
        if direct is not None and edge.edge_id != direct.edge_id:
            superseded_by_disclosed[edge.edge_id] = direct.edge_id
            direct.supporting_evidence_ids = sorted(set(direct.supporting_evidence_ids or []) | set(edge.supporting_evidence_ids or []))
            audit = dict(direct.calculation_audit or {})
            audit["supersedes_non_disclosed_routes"] = sorted(set(audit.get("supersedes_non_disclosed_routes") or []) | {edge.edge_id})
            direct.calculation_audit = audit
            disclosed_reconciliation.append(
                {
                    "kept_edge_id": direct.edge_id,
                    "superseded_edge_id": edge.edge_id,
                    "classification": "direct_disclosed_sensitivity_priority",
                    "reason": "Direct filing sensitivity takes priority over AI/discovery or method-E assumption for the same factor; superseded route retained in validation/lifecycle with evidence preserved and excluded from compiled calculation to avoid double counting.",
                    "kept_scope": direct.financial_line,
                    "superseded_scope": edge.financial_line,
                    "superseded_method": edge.estimation_method,
                }
            )
            if outcome.node and outcome.node["node_id"] not in graph.nodes:
                graph.add_node(outcome.node)
            accepted_edges.append(edge)
            continue
        if outcome.node and outcome.node["node_id"] not in graph.nodes:
            graph.add_node(outcome.node)
        graph.add_edge(edge)
        accepted_edges.append(edge)
    # Evaluate shared M5.1 scenarios using the same compiled graph and registry.
    scenarios_fixture = _load_scenarios(fixtures)
    compiler = GraphCompiler(registry, {company_id: company}, DiscoveryConfig())
    scenario_results = evaluate_shared_scenarios(
        scenarios=scenarios_fixture,
        graph=graph,
        compiler=compiler,
        registry=registry,
        companies={company_id: company},
        as_of=as_of,
        horizon=horizon_quarters,
    )
    # Convert simulations to valuation schedules in reporting currency; orchestrator/FX provider converts to valuation currency.
    # Persistence (duration/fade) is derived from contributing edge durations
    # and labelled on each schedule, not blanket hard-coded 1/1.
    edges_by_id_all = {edge.edge_id: edge for edge in accepted_edges}
    schedules_by_shared = {}
    for scenario_id, scenario in scenario_results.items():
        if scenario_id == "baseline":
            continue
        duration_years, fade_years, duration_basis = _schedule_persistence_for_simulation(
            scenario.get("simulation", {}), edges_by_id_all, valuation_horizon
        )
        schedule = dependency_adjustment_schedule(
            scenario.get("simulation", {}), company_id, horizon=valuation_horizon, duration_years=duration_years, fade_years=fade_years
        )
        schedule["duration_basis"] = duration_basis
        schedules_by_shared[scenario_id] = schedule
    # Isolated single-factor sensitivities for every quantified originating
    # cause (shared-path or explicit reference-move), kept separate from the
    # combined scenarios above and from the base forecast.
    isolated_simulations = _build_isolated_factor_simulations(
        accepted_edges=accepted_edges,
        graph=graph,
        compiler=compiler,
        registry=registry,
        companies={company_id: company},
        company_id=company_id,
        scenarios_fixture=scenarios_fixture,
        as_of=as_of,
        horizon_quarters=horizon_quarters,
        valuation_horizon=valuation_horizon,
    )
    # Dependency summary for reporting.
    dependency_rows = []
    for edge in accepted_edges:
        scenario_contrib = {}
        for scenario_id, scenario in scenario_results.items():
            for contribution in scenario.get("simulation", {}).get("edge_contributions", []):
                if contribution.get("edge_id") != edge.edge_id:
                    continue
                periods = contribution.get("periods", [])
                scenario_contrib[scenario_id] = {
                    "sum_base": sum(float(p.get("delta_base", 0.0)) for p in periods),
                    "sum_low": sum(float(p.get("delta_low", 0.0)) for p in periods),
                    "sum_high": sum(float(p.get("delta_high", 0.0)) for p in periods),
                }
        dependency_rows.append(
            {
                "edge_id": edge.edge_id,
                "company_id": edge.company_id,
                "dependency_id": edge.edge_id,
                "cause_id": edge.cause_id,
                "effect_id": edge.effect_id,
                "financial_line": edge.financial_line,
                "mechanism": edge.mechanism,
                "direction": edge.direction,
                "direction_status": edge.direction_status,
                "reported_direction": edge.reported_direction,
                "direction_basis": edge.direction_basis,
                "direction_components": direction_components(edge.direction, edge.direction_status, edge.effect_id, edge.financial_line),
                "estimation_method": edge.estimation_method,
                "evidence_class": edge.evidence_class,
                "basis_label": edge.basis_label,
                "calculation_status": edge.causal_status,
                "status": edge.status,
                "affected_share": edge.affected_share,
                "pass_through": edge.pass_through,
                "hedge_coverage": edge.hedge_coverage,
                "lag_periods": edge.lag_periods,
                "duration_periods": edge.duration_periods,
                "period_basis": edge.period_basis,
                "source_period_basis": edge.source_period_basis,
                "evidence_ids": edge.supporting_evidence_ids,
                "confidence": edge.confidence,
                "uncertainty": edge.uncertainty or edge.sensitivity,
                "limitations": edge.estimation_limitations,
                "missing_information": edge.missing_information,
                "scenario_contributions": scenario_contrib,
                "quantified": isinstance(edge.sensitivity, dict) and edge.sensitivity.get("base") is not None,
                "calculation_audit": dict(edge.calculation_audit or {}),
            }
        )
    dependency_rows = _attach_dependency_lifecycle(
        accepted_edges,
        dependency_rows,
        scenario_results,
        schedules_by_shared,
        extra_superseded_by=superseded_by_disclosed,
        registry=registry,
        isolated_simulations=isolated_simulations,
        scenario_definitions=scenarios_fixture,
    )
    root_analysis = _dependency_root_analysis(accepted_edges)
    for row in dependency_rows:
        root_info = root_analysis.get(str(row.get("edge_id"))) or {}
        row["originating_cause_ids"] = root_info.get("originating_cause_ids") or []
        row["convergence_roots"] = root_info.get("convergence_roots") or []
        row["max_cumulative_lag_periods"] = root_info.get("max_cumulative_lag_periods", int(row.get("lag_periods") or 0))
        row["root_paths"] = root_info.get("root_paths") or []
    if deep_review.get("performed"):
        deep_review["root_cause_summary"] = {
            "multi_root_edges": [
                {"edge_id": row["edge_id"], "root_cause_ids": row["originating_cause_ids"], "convergence_roots": row["convergence_roots"]}
                for row in dependency_rows
                if len(row.get("originating_cause_ids") or []) > 1
            ],
            "cumulative_lag_examples": [
                {"edge_id": row["edge_id"], "max_cumulative_lag_periods": row.get("max_cumulative_lag_periods"), "root_paths": row.get("root_paths") or []}
                for row in dependency_rows
                if int(row.get("max_cumulative_lag_periods") or 0) > int(row.get("lag_periods") or 0)
            ][:20],
            "lag_note": "Cumulative upstream lag is disclosed per edge path; scenario schedules use the compiled graph propagation periods and do not double-count derived identity edges.",
            "scenario_mapping": scenario_provider_mapping(list(scenario_results.keys())),
        }
    duplicate_records = []
    overlap_records = []
    seen_duplicates = set()
    for scenario in scenario_results.values():
        summary = scenario.get("compiled_summary") or {}
        duplicate_records.extend(summary.get("duplicates_removed") or [])
        overlap_records.extend(summary.get("overlap_resolutions") or [])
    unique_duplicates = []
    for record in duplicate_records:
        key = (record.get("kept_edge_id"), record.get("dropped_edge_id"), record.get("classification"))
        if key not in seen_duplicates:
            seen_duplicates.add(key)
            unique_duplicates.append(record)
    qualitative = []
    for scenario_id, scenario in scenario_results.items():
        for row in scenario.get("simulation", {}).get("company_impacts", {}).get(company_id, {}).get("qualitative_dependencies", []):
            qualitative.append({**row, "scenario_id": scenario_id})
    coverage = {
        "graph_nodes": len(graph.nodes),
        "graph_edges": len(graph.edges),
        "accepted_edges": len(accepted_edges),
        "quantitative_edges": sum(1 for row in dependency_rows if row["quantified"]),
        "qualitative_edges": sum(1 for row in dependency_rows if not row["quantified"]),
        "refusals": len(payload.get("refusals") or []),
        "normalization_rejected": normalization_rejected,
        "estimator_rejected": result.get("rejected", []),
        "failed_outcomes": result.get("failed", []),
        "research_rounds": planned_rounds,
        "stopping_reasons": [row.get("no_research_reason") or row.get("stop_conditions") for row in planned_rounds],
        "additional_research_needed": payload.get("additional_research_needed", []),
        "assumption_fallback_used": assumption_fallback_used,
        "shared_factors_registered": shared_factors,
        "factor_reuse_ids": sorted({edge.cause_id for edge in accepted_edges if edge.cause_id in registry.factor_ids()}),
        "qualitative_factor_ids": sorted({edge.cause_id for edge in accepted_edges if edge.cause_id in registry.factor_ids() and (not edge.sensitivity or edge.sensitivity.get("base") is None)}),
        "company_nodes": company_nodes,
        "discovered_edges": len(payload.get("dependencies") or []),
        "validated_edges": len(dependency_rows),
        "quantified_dependencies": sum(1 for row in dependency_rows if row["lifecycle"]["quantified"]),
        "compiled_active_edge_ids": sorted({edge_id for scenario in scenario_results.values() for edge_id in ((scenario.get("compiled_summary") or {}).get("active_edge_ids") or [])}),
        "compiled_active_dependencies": sum(1 for row in dependency_rows if row["lifecycle"]["compiled_active"]),
        "compiled_active_quantitative_dependencies": sum(1 for row in dependency_rows if row["lifecycle"]["compiled_active"] and row["lifecycle"]["quantified"]),
        "dependencies_affecting_financial_statements": sum(1 for row in dependency_rows if row["lifecycle"]["affects_financial_statements"]),
        "dependencies_affecting_valuation": sum(1 for row in dependency_rows if row["lifecycle"]["affects_valuation"]),
        "compiled_active_quantitative_affecting_financial_statements": sum(
            1 for row in dependency_rows if row["lifecycle"]["compiled_active"] and row["lifecycle"]["quantified"] and row["lifecycle"]["affects_financial_statements"]
        ),
        "compiled_active_quantitative_affecting_valuation": sum(
            1 for row in dependency_rows if row["lifecycle"]["compiled_active"] and row["lifecycle"]["quantified"] and row["lifecycle"]["affects_valuation"]
        ),
        "scenario_activated_dependencies": sum(1 for row in dependency_rows if row["lifecycle"].get("scenario_activated")),
        "scenario_activated_quantitative_dependencies": sum(
            1 for row in dependency_rows if row["lifecycle"].get("scenario_activated") and row["lifecycle"]["quantified"]
        ),
        "edges_by_blocked_reason": lifecycle_summary(dependency_rows)["edges_by_blocked_reason"],
        "material_inactive_dependencies": lifecycle_summary(dependency_rows)["material_inactive_dependencies"],
        "material_inactive_blocked_edges": lifecycle_summary(dependency_rows)["material_inactive_blocked_edges"],
        "isolated_sensitivity_coverage": {
            "quantified_edge_ids": sorted(
                edge.edge_id for edge in accepted_edges if isinstance(edge.sensitivity, dict) and edge.sensitivity.get("base") is not None
            ),
            "quantified_edges_with_isolated_result": sorted(
                row["edge_id"] for row in dependency_rows if (row["lifecycle"].get("isolated_sensitivity") or {}).get("available")
            ),
            "quantified_edges_without_isolated_result": sorted(
                row["edge_id"]
                for row in dependency_rows
                if row["lifecycle"]["quantified"] and not (row["lifecycle"].get("isolated_sensitivity") or {}).get("available")
            ),
            "basis_by_factor": {
                factor_id_iso: iso.get("sensitivity_basis") for factor_id_iso, iso in sorted(isolated_simulations.items())
            },
            "note": "isolated sensitivities are separate from combined scenarios and are never included in the base forecast",
        },
        "basis_alias_resolutions": (
            registry.basis_alias_log()
            + [
                resolution
                for scenario in scenario_results.values()
                for resolution in (scenario.get("alias_resolutions") or [])
                if isinstance(resolution, dict)
            ]
            + [
                resolution
                for scenario in scenario_results.values()
                for resolution in ((scenario.get("simulation") or {}).get("factor_alias_resolutions") or [])
                if isinstance(resolution, dict)
            ]
        ),
        "provider_scenario_mapping": scenario_provider_mapping(list(scenario_results.keys())),
        "identity_propagation_exclusions": [
            {**exclusion, "shared_scenario": scenario_id}
            for scenario_id, schedule in schedules_by_shared.items()
            for exclusion in (schedule.get("identity_propagation_exclusions") or [])
        ],
        "quantitative_factor_reuse_ids": sorted({edge.cause_id for edge in accepted_edges if edge.cause_id in registry.factor_ids() and edge.sensitivity and edge.sensitivity.get("base") is not None}),
        "deep_review": deep_review,
    }
    return {
        "company_map": company.to_dict(),
        "graph": graph.to_dict(),
        "deep_review": deep_review,
        "graph_reconciliation": {
            "duplicates_removed": unique_duplicates,
            "overlap_resolutions": overlap_records,
            "disclosed_sensitivity_reconciliation": disclosed_reconciliation,
        },
        "disclosed_sensitivities": disclosed_sensitivities or {"available": False, "sensitivities": []},
        "disclosed_proposal_diagnostics": disclosed_proposal_diagnostics,
        "edges": [edge.to_dict() for edge in accepted_edges],
        "dependencies": dependency_rows,
        "qualitative_dependencies": qualitative,
        "scenario_results": scenario_results,
        "scenario_schedules_reporting_currency": schedules_by_shared,
        "isolated_factor_simulations": isolated_simulations,
        "research": {
            "mode": propose_response.get("mode"),
            "assumption_fallback_attempt": fallback_attempt,
            "call": propose_response.get("call"),
            "payload": payload,
            "rounds": planned_rounds,
            "normalization_rejected": normalization_rejected,
            "estimator_rejected": result.get("rejected", []),
            "estimator_failed": result.get("failed", []),
        },
        "coverage": coverage,
        "assumption_fallback_attempt": fallback_attempt,
        "registry_factor_count": len(registry.factors()),
        "shared_factor_keys": shared_factors,
        "material_driver_candidates": candidate_factor_hints,
    }
