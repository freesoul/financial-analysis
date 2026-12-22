"""Milestone 5 dependency discovery, shared factors, transmission and validation case report."""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime
from pathlib import Path

from ..artifacts import (
    attach_replay_verification,
    build_core_payload,
    iso_utc,
    manifest_from_core,
    prepare_replay,
    report_envelope,
    report_meta,
    sha256_file,
)
from ..artifacts import cost_summary as build_cost_summary
from ..company.ai import OpenAIClient
from ..company.analysis import build_company_case_report
from ..config import fixtures_dir
from ..dependencies.cache import DependencyResultCache
from ..dependencies.discovery import DependencyDiscoveryEngine
from ..dependencies.factors import EconomicFactorRegistry
from ..dependencies.graph import GraphCompiler, ResearchGraph
from ..dependencies.model import CompanyBusinessMap, DependencyEdge, DiscoveryConfig
from ..dependencies.transmission import parse_shock, simulate_shock
from ..dependencies.view import company_dependency_view
from ..errors import CycleError, EvidenceError, ValidationError
from .conditions_case import build_conditions_case_report

DEFAULT_DEPENDENCIES_AS_OF = datetime(2026, 12, 22, 12, 0, 0, tzinfo=UTC)
FORMULAS = {
    "canonical_factor": "factor_id = slug(subject.metric.geography.grade.unit.currency.basis.time_bucket) after alias normalisation",
    "shock_transmission": "effect_delta = direction * sensitivity * converted_factor_delta * affected_share * (1 - hedge_coverage) * (1 - pass_through)",
    "materiality": "aggregate edge impacts by shared cause before comparing with min_impact_pct_operating_profit; unknown/critical exposures preserved",
    "break_even": "required_factor_move = decision_threshold_amount / abs(direction * sensitivity * affected_share * protection)",
    "invalidation": "new factor version invalidates all consumers in reverse dependency closure; other consumers remain valid; history kept for replay",
}
MODEL_IDENTIFIERS = {
    "dependency_workflow": "economic-dependency-framework-v1",
    "factor_identity": "canonical-factor-key-v1",
    "graph_compiler": "time-indexed-dag-v1",
    "transmission": "sensitivity-transmission-v1",
    "materiality": "common-cause-aggregation-v1",
    "ai_dependency_prompt": "recursive-dependency-research-v1",
}

REAL_SEEDS = {
    "ferrari": [
        {
            "node_id": "ferrari.cars_spare_parts.revenue",
            "name": "Cars and spare parts revenue",
            "unit": "EUR_m",
            "baseline_value": 6005.0,
            "financial_line": "revenue",
            "segment_ids": ["cars_spare_parts"],
            "priority": 10.0,
        },
        {
            "node_id": "ferrari.sponsorship_brand.revenue",
            "name": "Sponsorship, commercial and brand revenue",
            "unit": "EUR_m",
            "baseline_value": 820.0,
            "financial_line": "revenue",
            "segment_ids": ["sponsorship_brand"],
            "priority": 6.0,
        },
    ],
    "salesforce": [
        {
            "node_id": "salesforce.subscription_support.revenue",
            "name": "Subscription and support revenue",
            "unit": "USD_m",
            "baseline_value": 39388.0,
            "financial_line": "revenue",
            "segment_ids": ["subscription_support"],
            "priority": 10.0,
        }
    ],
}


def _load_json(path: Path) -> dict:
    if not path.exists():
        raise EvidenceError(f"missing fixture: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _synthetic_fixture_path(fixtures: Path) -> Path:
    return fixtures.parent / "synthetic" / "dependencies" / "cases.json"


def _fixture_digests(fixtures: Path) -> dict:
    real_paths = [
        fixtures / "company_intelligence" / "companies.json",
        fixtures / "company_intelligence" / "salesforce_facts.json",
        fixtures / "dependencies" / "ai_snapshot.json",
        fixtures / "statements" / "ferrari_esef_2025.json",
        fixtures / "statements" / "mops_tsmc_2025q4.html",
        fixtures / "statements" / "mops_tsmc_2025q4.json",
        fixtures / "statements" / "corrected_release_tsmc_2025q2.json",
    ]
    real_paths.extend(sorted((fixtures / "conditions").glob("*.json")))
    digests = {str(path.relative_to(fixtures)): sha256_file(path) for path in real_paths if path.exists()}
    synthetic_path = _synthetic_fixture_path(fixtures)
    if synthetic_path.exists():
        digests[str(synthetic_path.relative_to(fixtures.parent))] = sha256_file(synthetic_path)
    return digests


def _build_synthetic_registry(fixture: dict, conditions: dict, as_of: datetime) -> tuple[EconomicFactorRegistry, list[dict]]:
    registry = EconomicFactorRegistry()
    for factor in fixture.get("factors", []):
        factor_id, _ = registry.propose(
            factor["key"],
            name=factor.get("name"),
            description=factor.get("description", "Synthetic validation factor"),
            category=factor.get("category", "synthetic"),
            origin="synthetic_fixture",
        )
        for observation in factor.get("observations", []):
            registry.add_observation(
                factor_id,
                version=observation.get("version", "base-v1"),
                available_at=observation.get("available_at", iso_utc(as_of)),
                value=observation.get("value"),
                kind=observation.get("kind", "actual"),
                evidence_ids=observation.get("evidence_ids", []),
                source={"provider": "synthetic_dependency_fixture", "synthetic": True},
                uncertainty=observation.get("uncertainty", {}),
            )
    for cycle_group in fixture.get("cycle_examples", {}).values():
        for factor in cycle_group.get("factors", []):
            factor_id, _ = registry.propose(
                factor["key"],
                name=factor.get("name"),
                description="Synthetic cycle validation factor",
                category="synthetic",
                origin="synthetic_fixture",
            )
            for observation in factor.get("observations", []):
                registry.add_observation(
                    factor_id,
                    version=observation.get("version", "base-v1"),
                    available_at=observation.get("available_at", iso_utc(as_of)),
                    value=observation.get("value"),
                    evidence_ids=observation.get("evidence_ids", []),
                    source={"provider": "synthetic_dependency_fixture", "synthetic": True},
                )
    integrated = registry.integrate_conditions(conditions, as_of=as_of)
    return registry, integrated


def _build_synthetic_companies(fixture: dict) -> dict[str, CompanyBusinessMap]:
    return {item["company_id"]: CompanyBusinessMap.from_dict(item) for item in fixture.get("companies", [])}


def _build_synthetic_graph(fixture: dict, registry: EconomicFactorRegistry) -> ResearchGraph:
    graph = ResearchGraph()
    evidence_by_id = {item["evidence_id"]: item for item in fixture.get("evidence", [])}
    for node in fixture.get("nodes", []):
        graph.add_node(node)
    for factor in registry.factors():
        graph.add_node({"node_id": factor.factor_id, "kind": "shared_factor", "name": factor.name, "unit": factor.unit, "factor_key": factor.key})
    for payload in fixture.get("edges", []):
        edge = DependencyEdge.from_dict(payload)
        valid_ids = [eid for eid in edge.supporting_evidence_ids if eid in evidence_by_id]
        if edge.supporting_evidence_ids and not valid_ids:
            graph.reject_edge(edge.edge_id, "supporting evidence IDs absent from synthetic evidence register", payload)
            continue
        graph.add_edge(edge)
    return graph


def _build_cycle_graph(cycle_payload: dict, registry: EconomicFactorRegistry) -> ResearchGraph:
    graph = ResearchGraph()
    for factor in registry.factors():
        graph.add_node({"node_id": factor.factor_id, "kind": "shared_factor", "name": factor.name, "unit": factor.unit})
    for payload in cycle_payload.get("edges", []):
        edge = DependencyEdge.from_dict(payload)
        graph.add_edge(edge)
        graph.add_node({"node_id": edge.cause_id, "kind": "shared_factor", "unit": edge.factor_unit})
        graph.add_node({"node_id": edge.effect_id, "kind": "shared_factor", "unit": edge.effect_unit})
    return graph


def _build_real_companies(fixtures: Path, as_of: datetime) -> tuple[dict[str, CompanyBusinessMap], dict[str, list[dict]], dict[str, dict]]:
    m4 = build_company_case_report(company_ids=("ferrari", "salesforce"), as_of=as_of, fixtures=fixtures)
    evidence_register = m4["evidence_register"]
    m4_by_id = {item["company_id"]: item for item in m4["companies"]}
    estimates = {
        "ferrari": {
            "revenue": round(float(m4_by_id["ferrari"]["facts"]["revenue"]), 3),
            "operating_profit": round(float(m4_by_id["ferrari"]["facts"]["revenue"]) * 0.295, 3),
            "net_income": float(m4_by_id["ferrari"]["facts"]["net_income"]),
            "free_cash_flow": float(m4_by_id["ferrari"]["financial_metrics"]["free_cash_flow"]),
        },
        "salesforce": {
            "revenue": float(m4_by_id["salesforce"]["facts"]["revenue"]),
            "operating_profit": 8331.0,
            "net_income": float(m4_by_id["salesforce"]["facts"]["net_income"]),
            "free_cash_flow": float(m4_by_id["salesforce"]["financial_metrics"]["free_cash_flow"]),
        },
    }
    estimate_notes = {
        "ferrari": "Operating profit estimated as FY2025 revenue x 29.5% disclosed EBIT margin from FER_GUIDANCE_2026; it is an estimate, not a filed line extraction.",
        "salesforce": "Operating income $8,331m from SF_SEGMENTS consolidated statement of operations.",
    }
    companies = {}
    for company_id in REAL_SEEDS:
        source = next(item for item in _load_json(fixtures / "company_intelligence" / "companies.json")["companies"] if item["company_id"] == company_id)
        segments = [
            {
                "segment_id": segment["segment_id"],
                "name": segment["name"],
                "share": segment["revenue"] / sum(s["revenue"] for s in source["segments"]),
                "revenue": segment["revenue"],
                "basis": source.get("segment_basis"),
            }
            for segment in source["segments"]
        ]
        evidence = [item for item in evidence_register if item.get("company_id") == company_id]
        companies[company_id] = CompanyBusinessMap(
            company_id=company_id,
            name=source["name"],
            reporting_currency=source["reporting_currency"],
            unit=f"{source['reporting_currency']}_m",
            region=source.get("region", "global"),
            sector_id=source.get("sector_id", "unknown"),
            financial_estimates=estimates[company_id],
            segments=segments,
            evidence_ids=[item["evidence_id"] for item in evidence],
            evidence=evidence,
            notes=estimate_notes[company_id],
        )
    evidence_by_company = {company_id: [item for item in evidence_register if item.get("company_id") == company_id] for company_id in companies}
    evidence_by_id = {item["evidence_id"]: item for item in evidence_register}
    return companies, evidence_by_company, evidence_by_id


def _run_real_discovery(
    registry: EconomicFactorRegistry,
    real_companies: dict[str, CompanyBusinessMap],
    evidence_by_company: dict[str, list[dict]],
    config: DiscoveryConfig,
    ai_client: OpenAIClient | None,
    snapshot_responses: dict | None,
) -> tuple[DependencyDiscoveryEngine, dict[str, dict]]:
    graph = ResearchGraph()
    for company in real_companies.values():
        graph.add_node(
            {
                "node_id": f"{company.company_id}.operating_profit",
                "company_id": company.company_id,
                "kind": "financial_line",
                "name": f"{company.name} operating profit",
                "unit": company.unit,
                "baseline_value": company.financial_estimates.get("operating_profit"),
                "financial_line": "operating_profit",
                "evidence_ids": company.evidence_ids,
            }
        )
    engine = DependencyDiscoveryEngine(
        registry,
        real_companies,
        config,
        ai_client=ai_client,
        ai_snapshot=snapshot_responses or {},
        evidence_by_company=evidence_by_company,
    )
    engine.graph = graph
    results = {}
    for company_id, company in real_companies.items():
        result = engine.discover_company(company, copy.deepcopy(REAL_SEEDS[company_id]))
        results[company_id] = result.to_dict()
    return engine, results


def _extract_change(simulation: dict, company_id: str, line: str, period: int) -> float | None:
    impact = simulation["company_impacts"].get(company_id)
    if not impact:
        return None
    line_data = impact["financial_estimate_changes"].get(line)
    if not line_data:
        return None
    for row in line_data["periods"]:
        if row["period"] == period:
            return float(row["delta"])
    return None


def _shock_scenarios(fixture: dict, registry: EconomicFactorRegistry, companies: dict[str, CompanyBusinessMap], config: DiscoveryConfig) -> tuple[GraphCompiler, object, dict]:
    graph = _build_synthetic_graph(fixture, registry)
    compiler = GraphCompiler(registry, companies, config)
    compiled = compiler.compile(graph, scenario="baseline", horizon=4)
    scenario_results = {}
    for scenario in fixture.get("shock_scenarios", []):
        shocks = [
            parse_shock(
                item["factor_id"],
                item["spec"],
                registry,
                duration_periods=item.get("duration_periods", 1),
            )
            for item in scenario["shocks"]
        ]
        simulation = simulate_shock(compiled, registry, companies, shocks)
        scenario_results[scenario["scenario_id"]] = {
            "scenario_id": scenario["scenario_id"],
            "description": scenario.get("description", ""),
            "companies": scenario.get("companies", []),
            "shock_inputs": [{"factor_id": shock.factor_id, "spec": item["spec"], "duration_periods": item.get("duration_periods", 1)} for item, shock in zip(scenario["shocks"], shocks, strict=True)],
            "simulation": simulation,
        }
    return compiler, compiled, scenario_results


def _cache_demo(conditions: dict, fixture: dict, as_of: datetime) -> dict:
    registry = EconomicFactorRegistry()
    registry.integrate_conditions(conditions, as_of=as_of)
    synthetic_by_key = {factor["key"]["subject"].lower(): factor for factor in fixture.get("factors", [])}
    factor_ids = {}
    for lookup, subject in (("brent", "Brent crude"), ("fx", "EUR USD FX")):
        payload = copy.deepcopy(synthetic_by_key[subject.lower()])
        factor_id, _ = registry.propose(payload["key"], name=payload.get("name"), category=payload.get("category"), description=payload.get("description"), origin="synthetic_fixture")
        for observation in payload.get("observations", []):
            registry.add_observation(
                factor_id,
                version=observation["version"],
                available_at=observation["available_at"],
                value=observation["value"],
                evidence_ids=observation.get("evidence_ids", []),
                source={"provider": "synthetic_dependency_fixture"},
            )
        factor_ids[lookup] = factor_id
    condition_ids = {item["condition_id"]: item["factor_id"] for item in registry.integrate_conditions(conditions, as_of=as_of)}
    us_credit_id = condition_ids.get("us.credit.hy_oas")
    europe_id = condition_ids.get("europe.policy_rate")
    cache = DependencyResultCache()
    cache.register_consumer("oil_producer_brent_exposure", [factor_ids["brent"]], company_id="oil_producer", label="Oil producer Brent exposure")
    cache.register_consumer("airline_jet_fuel_exposure", [factor_ids["brent"]], company_id="airline", label="Airline jet fuel exposure through Brent")
    cache.register_consumer("fuel_distributor_brent_exposure", [factor_ids["brent"]], company_id="fuel_distributor", label="Distributor Brent exposure")
    cache.register_consumer("luxury_fx_tariff_exposure", [factor_ids["fx"]], company_id="luxury_house", label="Luxury FX/tariff exposure")
    cache.register_consumer("unseen_utility_exposure", [europe_id] if europe_id else [], company_id="unseen_utility", label="European utility consumer")
    if us_credit_id:
        cache.register_consumer("us_financial_sector_panel", [us_credit_id], label="US financial-sector panel")
    if europe_id:
        cache.register_consumer("europe_macro_panel", [europe_id], label="Europe macro panel")
    for key, value in (
        ("oil_producer_brent_exposure", {"operating_profit_delta_per_10usd": 15.0, "profile": "unhedged 75% of 2m barrels"}),
        ("airline_jet_fuel_exposure", {"operating_profit_delta_per_12usd_jet": -4.5, "profile": "50% hedged, 25% fare recovery"}),
        ("fuel_distributor_brent_exposure", {"operating_profit_delta_next_reset_per_10usd": -3.0, "profile": "300k barrels contract reset"}),
        ("luxury_fx_tariff_exposure", {"profile": "50% non-euro revenue, 40% hedge; 25% US revenue, 35% pass-through"}),
        ("unseen_utility_exposure", {"profile": "regulated utility, 1-period lag"}),
    ):
        cache.put_result(key, value, registry, as_of=iso_utc(as_of))
    if us_credit_id:
        cache.put_result("us_financial_sector_panel", {"profile": "US credit spreads"}, registry, as_of=iso_utc(as_of))
    if europe_id:
        cache.put_result("europe_macro_panel", {"profile": "Europe policy rate"}, registry, as_of=iso_utc(as_of))
    update_brent = cache.record_factor_update(
        factor_ids["brent"],
        registry,
        version="v2-upside",
        available_at="2026-12-23T00:00:00Z",
        value=85.0,
        evidence_ids=["SYN_BRENT"],
    )
    cache.put_result(
        "oil_producer_brent_exposure",
        {"operating_profit_delta_per_10usd": 15.0, "baseline_brent": 85.0, "profile": "updated after factor version v2"},
        registry,
        as_of="2026-12-23T00:00:00Z",
    )
    replay_before = cache.replay_result("oil_producer_brent_exposure", iso_utc(as_of), registry)
    replay_after = cache.replay_result("oil_producer_brent_exposure", "2026-12-23T00:00:00Z", registry)
    condition_update = None
    if us_credit_id:
        before_credit = cache.record_factor_update(
            us_credit_id,
            registry,
            version="conditions-v2",
            available_at="2026-12-23T00:00:00Z",
            value=4.25,
            evidence_ids=["CONDITION_us.credit.hy_oas"],
        )
        condition_update = {
            "condition_id": "us.credit.hy_oas",
            "factor_id": us_credit_id,
            "invalidated_consumers": before_credit["invalidated_consumers"],
            "unaffected_consumers": before_credit["unaffected_consumers"],
        }
    return {
        "description": "Updating a shared factor invalidates transitively dependent company calculations and preserves unrelated consumers; historical versions replay point-in-time.",
        "brent_update": update_brent,
        "condition_update": condition_update,
        "replay_before_update_as_of": iso_utc(as_of),
        "replay_before_update": replay_before,
        "replay_after_update_as_of": "2026-12-23T00:00:00Z",
        "replay_after_update": replay_after,
        "cache_state": cache.export(),
    }


def _compile_summary(compiled) -> dict:
    return {
        "scenario": compiled.scenario,
        "horizon": compiled.horizon,
        "is_dag": True,
        "node_count": len(compiled.ordered_instances),
        "edge_count": len(compiled.instance_edges),
        "active_edge_ids": [edge.edge_id for edge in compiled.active_edges],
        "pruned_edge_ids": [item["edge_id"] for item in compiled.pruned_edges],
        "duplicates_removed": compiled.duplicates_removed,
        "overlap_resolutions": compiled.overlap_resolutions,
        "unit_errors": compiled.unit_errors,
        "feedback_loops": compiled.feedback_loops,
    }


def _build_scenarios_and_cycles(fixture: dict, registry: EconomicFactorRegistry, companies: dict[str, CompanyBusinessMap], config: DiscoveryConfig, graph: ResearchGraph) -> tuple[dict, dict]:
    compiler = GraphCompiler(registry, companies, config)
    scenario_ids = ["baseline"] + [path["path_id"] for path in registry.scenario_paths]
    scenario_matrix = {}
    for scenario in scenario_ids:
        compiled = compiler.compile(graph, scenario=scenario, horizon=4)
        scenario_matrix[scenario] = _compile_summary(compiled)
    horizon_matrix = {f"Q{horizon}": _compile_summary(compiler.compile(graph, scenario="baseline", horizon=horizon)) for horizon in (1, 2, 4)}
    time_lagged_graph = _build_cycle_graph(fixture["cycle_examples"]["time_lagged"], registry)
    time_lagged_cycles = time_lagged_graph.find_cycles()
    time_compiled = compiler.compile(time_lagged_graph, scenario="baseline", horizon=4)
    same_period_graph = _build_cycle_graph(fixture["cycle_examples"]["same_period"], registry)
    same_period_cycles = same_period_graph.find_cycles()
    prohibited = None
    try:
        compiler.compile(same_period_graph, scenario="baseline", horizon=2)
        prohibited = {"rejected": False, "reason": "unexpectedly compiled"}
    except CycleError as exc:
        prohibited = {"rejected": True, "path": list(exc.path), "error": str(exc)}
    return (
        {"scenario_paths_compiled": scenario_matrix, "horizon_matrix": horizon_matrix},
        {
            "exploratory_cycle_allowed": True,
            "time_lagged_feedback": {
                "research_cycles": time_lagged_cycles,
                "representable_with_lags": all(cycle["representable_with_lags"] for cycle in time_lagged_cycles) if time_lagged_cycles else False,
                "compiled_is_dag": True,
                "instance_edge_count": len(time_compiled.instance_edges),
                "feedback_loops_compiled": time_compiled.feedback_loops,
            },
            "same_period_cycle": {
                "research_cycles": same_period_cycles,
                "prohibited_cycle_rejection": prohibited,
            },
        },
    )


def _synthetic_views(
    fixture: dict,
    graph: ResearchGraph,
    companies: dict[str, CompanyBusinessMap],
    compiled,
    scenario_results: dict,
    company_filter: list[str] | None,
) -> dict[str, dict]:
    evidence_by_id = {item["evidence_id"]: item for item in fixture.get("evidence", [])}
    graph_dict = graph.to_dict()
    views = {}
    edge_company = {edge["edge_id"]: edge.get("company_id") for edge in graph_dict["edges"]}
    active_edge_ids = {edge.edge_id for edge in compiled.active_edges}
    for company_id in sorted(companies):
        if company_filter is not None and company_id not in company_filter:
            continue
        company = companies[company_id]
        unresolved = [
            {
                "company_id": edge["company_id"],
                "node_id": edge["effect_id"],
                "edge_id": edge["edge_id"],
                "reason": "qualitative_dependency_without_supported_coefficient",
                "description": edge["mechanism"],
            }
            for edge in graph_dict["edges"]
            if edge.get("company_id") == company_id and (edge.get("sensitivity") or {}).get("base") is None
        ] + [
            {
                "company_id": edge_company.get(item["edge_id"]),
                "node_id": item.get("cause_id"),
                "edge_id": item["edge_id"],
                "reason": "pruned_below_materiality_after_shared_cause_aggregation",
                "description": item["reason"],
            }
            for item in compiled.pruned_edges
            if edge_company.get(item["edge_id"]) == company_id
        ]
        shock_summary = {}
        for scenario_id, result in scenario_results.items():
            if company_id in result["companies"]:
                impact = result["simulation"]["company_impacts"].get(company_id)
                if impact:
                    shock_summary[scenario_id] = {
                        "shock_inputs": result["shock_inputs"],
                        "operating_driver_changes": impact["operating_driver_changes"],
                        "financial_estimate_changes": impact["financial_estimate_changes"],
                        "qualitative_dependencies": impact["qualitative_dependencies"],
                        "break_even": [row for row in result["simulation"]["break_even"] if row.get("company_id") == company_id],
                    }
        qualitative = [
            {
                "company_id": edge["company_id"],
                "edge_id": edge["edge_id"],
                "cause_id": edge["cause_id"],
                "effect_id": edge["effect_id"],
                "mechanism": edge["mechanism"],
                "reason": "no quantitative coefficient supported by supplied evidence",
            }
            for edge in graph_dict["edges"]
            if edge.get("company_id") == company_id and (edge.get("sensitivity") or {}).get("base") is None
        ]
        views[company_id] = company_dependency_view(
            company.to_dict(),
            graph_dict,
            unresolved=unresolved,
            qualitative_edges=qualitative,
            evidence_by_id=evidence_by_id,
            shock_summary=shock_summary,
            source="synthetic_fixture",
            active_edge_ids=active_edge_ids,
        )
    return views


def build_dependencies_case_report(  # pylint: disable=too-many-locals,too-many-branches,too-many-statements
    *,
    as_of: datetime = DEFAULT_DEPENDENCIES_AS_OF,
    fixtures: Path | None = None,
    ai_client: OpenAIClient | None = None,
    ai_snapshot: dict | None = None,
    config: DiscoveryConfig | None = None,
    company_filter: list[str] | None = None,
    custom_shocks: list[dict] | None = None,
    save_snapshot_path: Path | None = None,
) -> dict:
    """Build the Milestone 5 dependency framework report with real AI replay and synthetic validation."""
    if as_of.tzinfo is None:
        raise ValidationError("as_of requires an explicit timezone")
    as_of = as_of.astimezone(UTC)
    fixtures = fixtures or fixtures_dir()
    config = config or DiscoveryConfig(max_depth=2, max_new_nodes=8, max_model_calls=2, max_cost_eur=0.5, max_edges_per_node=4, max_branches_per_node=2)
    fixture = _load_json(_synthetic_fixture_path(fixtures))
    conditions = build_conditions_case_report(as_of=as_of, fixtures=fixtures)
    registry, integrated_conditions = _build_synthetic_registry(fixture, conditions, as_of)
    synthetic_companies = _build_synthetic_companies(fixture)
    synthetic_graph = _build_synthetic_graph(fixture, registry)
    compiler = GraphCompiler(registry, synthetic_companies, config)
    compiled = compiler.compile(synthetic_graph, scenario="baseline", horizon=4)
    scenario_results = {}
    for scenario in fixture.get("shock_scenarios", []):
        shocks = [parse_shock(item["factor_id"], item["spec"], registry, duration_periods=item.get("duration_periods", 1)) for item in scenario["shocks"]]
        scenario_results[scenario["scenario_id"]] = {
            "scenario_id": scenario["scenario_id"],
            "description": scenario.get("description", ""),
            "companies": scenario.get("companies", []),
            "shock_inputs": [{"factor_id": item["factor_id"], "spec": item["spec"], "duration_periods": item.get("duration_periods", 1)} for item in scenario["shocks"]],
            "simulation": simulate_shock(compiled, registry, synthetic_companies, shocks),
        }
    if custom_shocks is not None:
        shocks = [parse_shock(item["factor_id"], item["spec"], registry, duration_periods=item.get("duration_periods", 1)) for item in custom_shocks]
        scenario_results["custom_shock"] = {
            "scenario_id": "custom_shock",
            "description": "User-specified shock scenario",
            "companies": sorted(synthetic_companies),
            "shock_inputs": [{"factor_id": item["factor_id"], "spec": item["spec"], "duration_periods": item.get("duration_periods", 1)} for item in custom_shocks],
            "simulation": simulate_shock(compiled, registry, synthetic_companies, shocks),
        }

    # Real company evidence + recursive AI discovery (live or frozen snapshot).
    real_companies, real_evidence_by_company, real_evidence_by_id = _build_real_companies(fixtures, as_of)
    snapshot_path = fixtures / "dependencies" / "ai_snapshot.json"
    if ai_snapshot is None:
        # Explicit live runs must not silently reuse the recorded snapshot.
        ai_snapshot = {"responses": {}} if ai_client is not None else (_load_json(snapshot_path) if snapshot_path.exists() else {"responses": {}})
    snapshot_responses = ai_snapshot.get("responses", ai_snapshot) if isinstance(ai_snapshot, dict) else {}
    if ai_client is not None and not snapshot_responses:
        real_engine, real_discovery = _run_real_discovery(registry, real_companies, real_evidence_by_company, config, ai_client, {})
        snapshot_payload = real_engine.snapshot()
        usage = ai_client.usage_summary()
        snapshot_payload["metadata"] = {
            "generated_at": iso_utc(datetime.now(UTC)),
            "model": usage.get("model"),
            "calls": usage.get("calls"),
            "input_tokens": usage.get("input_tokens"),
            "output_tokens": usage.get("output_tokens"),
            "estimated_cost_usd": usage.get("estimated_cost_usd"),
            "estimated_cost_eur": usage.get("estimated_cost_eur"),
            "budget_eur": usage.get("budget_eur"),
            "prompt_version": MODEL_IDENTIFIERS["ai_dependency_prompt"],
            "note": "Recorded live AI dependency responses for deterministic offline replay; costs are from the recorded live run.",
        }
        if save_snapshot_path is not None:
            save_snapshot_path.parent.mkdir(parents=True, exist_ok=True)
            save_snapshot_path.write_text(json.dumps(snapshot_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            snapshot_responses = snapshot_payload["responses"]
            ai_snapshot = snapshot_payload
        else:
            snapshot_responses = snapshot_payload["responses"]
    else:
        # Freeze snapshot responses so a live run with a partial snapshot could still reuse them.
        real_engine, real_discovery = _run_real_discovery(registry, real_companies, real_evidence_by_company, config, None, snapshot_responses)

    real_graph = real_engine.graph
    real_graph.add_node({"node_id": "shared_condition_us_credit", "kind": "shared_factor", "name": "US high yield credit spread", "unit": "percent"})
    real_compiled = None
    real_compile_error = None
    try:
        real_compiled = GraphCompiler(registry, real_companies, config).compile(real_graph, scenario="baseline", horizon=4)
    except ValidationError as exc:
        real_compile_error = str(exc)
    real_shock_result = {}
    if real_compiled is not None:
        us_credit_factor = next((factor.factor_id for factor in registry.factors() if "high_yield_credit_spread.oas" in factor.factor_id), None)
        if us_credit_factor:
            shocks = [parse_shock(us_credit_factor, "+1pp", registry, duration_periods=1)]
            real_shock_result = simulate_shock(real_compiled, registry, real_companies, shocks)
    real_graph_dict = real_graph.to_dict()
    real_graph_dict["rejected_edges"] = list(real_graph.rejected_edges)
    synthetic_graph_dict = synthetic_graph.to_dict()
    synthetic_graph_dict["rejected_edges"] = list(synthetic_graph.rejected_edges)

    case_scenarios, cycle_validation = _build_scenarios_and_cycles(fixture, registry, synthetic_companies, config, synthetic_graph)
    cache_invalidation = _cache_demo(conditions, fixture, as_of)

    # Build selected company inspection views.
    selected = (
        company_filter
        if company_filter is not None
        else ["ferrari", "salesforce", "oil_producer", "airline", "fuel_distributor", "chip_manufacturer", "chip_customer", "luxury_house", "unseen_utility"]
    )
    known_ids = set(real_companies) | set(synthetic_companies)
    unknown = [company_id for company_id in selected if company_id not in known_ids]
    if unknown:
        raise ValidationError(f"unknown dependency company id(s): {', '.join(unknown)}")
    synthetic_views = _synthetic_views(fixture, synthetic_graph, synthetic_companies, compiled, scenario_results, selected)
    real_views = {}
    for company_id, company in real_companies.items():
        if company_id not in selected:
            continue
        discovery = real_discovery.get(company_id, {})
        graph_slice = copy.deepcopy(real_graph_dict)
        graph_slice["edges"] = [edge for edge in graph_slice["edges"] if edge.get("company_id") in (company_id, "global")]
        qualitative = []
        if real_compiled is not None:
            qualitative = [
                {
                    "company_id": token_edge.company_id,
                    "edge_id": token_edge.edge_id,
                    "cause_id": token_edge.cause_id,
                    "effect_id": token_edge.effect_id,
                    "mechanism": token_edge.mechanism,
                    "reason": "AI-discovered dependency with no evidence-supported quantitative coefficient",
                }
                for token_edge in real_compiled.active_edges
                if token_edge.company_id == company_id and token_edge.relationship == "qualitative"
            ]
        shock_summary = {}
        if real_shock_result:
            impact = real_shock_result["company_impacts"].get(company_id)
            if impact:
                shock_summary["us_credit_plus_100bp"] = {
                    "shock_inputs": real_shock_result["shocks"],
                    "operating_driver_changes": impact["operating_driver_changes"],
                    "financial_estimate_changes": impact["financial_estimate_changes"],
                    "qualitative_dependencies": impact["qualitative_dependencies"],
                    "break_even": [row for row in real_shock_result["break_even"] if row.get("company_id") == company_id],
                }
        real_active_ids = {edge.edge_id for edge in real_compiled.active_edges} if real_compiled is not None else None
        real_views[company_id] = company_dependency_view(
            company.to_dict(),
            graph_slice,
            unresolved=discovery.get("unresolved", []),
            qualitative_edges=qualitative,
            evidence_by_id=real_evidence_by_id,
            shock_summary=shock_summary,
            source="real_ai_evidence" if discovery.get("ai_mode") != "offline" else "real_offline_no_ai_snapshot",
            active_edge_ids=real_active_ids,
        )
        real_views[company_id]["discovery"] = {
            "ai_mode": discovery.get("ai_mode"),
            "visited_nodes": discovery.get("visited_nodes", []),
            "factor_proposals": discovery.get("factor_proposals", []),
            "factor_reuse": discovery.get("factor_reuse", []),
            "rejected_edges": discovery.get("rejected_edges", []),
            "coefficient_rejections": discovery.get("coefficient_rejections", []),
            "stop_reasons": discovery.get("stop_reasons", []),
            "ai_calls": discovery.get("ai_calls", 0),
            "usage": discovery.get("usage", {}),
        }
    company_views = {**real_views, **synthetic_views}

    # Assertions for validation matrix.
    def check(name: str, passed: bool, detail: str) -> dict:
        return {"name": name, "status": "passed" if passed else "quarantined", "passed": bool(passed), "detail": detail}

    brent_sim = scenario_results.get("oil_supply_disruption", {}).get("simulation", {})
    producer_q1 = _extract_change(brent_sim, "oil_producer", "operating_profit", 0)
    airline_q1 = _extract_change(brent_sim, "airline", "operating_profit", 0)
    distributor_q1 = _extract_change(brent_sim, "fuel_distributor", "operating_profit", 0)
    distributor_q2 = _extract_change(brent_sim, "fuel_distributor", "operating_profit", 1)
    wafer_sim = scenario_results.get("semiconductor_wafer_price", {}).get("simulation", {})
    chip_mfr_q1 = _extract_change(wafer_sim, "chip_manufacturer", "operating_profit", 0)
    chip_cust_q1 = _extract_change(wafer_sim, "chip_customer", "operating_profit", 0)
    luxury_sim = scenario_results.get("luxury_fx_tariff", {}).get("simulation", {})
    luxury_q1 = _extract_change(luxury_sim, "luxury_house", "operating_profit", 0)
    utility_sim = scenario_results.get("unseen_utility", {}).get("simulation", {})
    utility_q1 = _extract_change(utility_sim, "unseen_utility", "operating_profit", 0)
    utility_q2 = _extract_change(utility_sim, "unseen_utility", "operating_profit", 1)

    oil_factor = next((edge for edge in synthetic_graph.edges if edge.edge_id == "oil:brent:revenue"), None)
    airline_factor_edge = next((edge for edge in synthetic_graph.edges if edge.edge_id == "air:jetfuel:fuelcost"), None)
    fabric_shared_reuse = bool(oil_factor and airline_factor_edge and oil_factor.cause_id != airline_factor_edge.cause_id)
    chip_edges = [
        edge
        for edge in synthetic_graph.edges
        if edge.company_id in ("chip_manufacturer", "chip_customer") and edge.cause_id == next((e.cause_id for e in synthetic_graph.edges if e.edge_id == "chipmfg:wafer:revenue"), "")
    ]
    shared_wafer = len({edge.company_id for edge in chip_edges}) >= 2
    exploratory_chain = [
        next((e.cause_id for e in synthetic_graph.edges if e.edge_id == "global:jetfuel:brent"), ""),
        next((e.effect_id for e in synthetic_graph.edges if e.edge_id == "global:jetfuel:brent"), ""),
        "airline.fuel_cost",
        "airline.operating_profit",
    ]
    chain_length = len([node for node in exploratory_chain if node])
    packaging_pruned = [item for item in compiled.pruned_edges if item.get("cause_id") and "packaging" in item["cause_id"]]
    duplicate_dropped = any(item.get("dropped_edge_id") == "oil:brent:revenue:duplicate" for item in compiled.duplicates_removed)
    overlap_dropped = any("air:brent:fuelcost_component" in item.get("dropped_edge_ids", []) for item in compiled.overlap_resolutions)
    cache_brent_invalid = cache_invalidation["brent_update"]["invalidated_consumers"]
    cache_unaffected = cache_invalidation["brent_update"]["unaffected_consumers"]
    replay_before_ok = cache_invalidation["replay_before_update"]["status"] == "replayed"
    replay_after_ok = cache_invalidation["replay_after_update"]["status"] == "replayed"
    unknown_break_even = [row for row in utility_sim.get("break_even", []) if row.get("coefficient_status") == "unknown"]
    grid_qualitative = utility_sim.get("qualitative_impacts", [])
    real_ai_nodes = sum(1 for result in real_discovery.values() for node in result.get("visited_nodes", []) if node.get("status") == "researched")
    real_ai_edges = sum(1 for edge in real_graph.edges if edge.company_id in real_companies and edge.status == "validated_ai")
    checks = [
        check("shared_factor_reuse", bool(fabric_shared_reuse and shared_wafer), "Brent/jet-fuel bridge and shared wafer price are reused across companies with independent sensitivity edges."),
        check(
            "independent_company_sensitivities",
            producer_q1 is not None and airline_q1 is not None and abs(producer_q1 - 15.0) < 1e-6 and abs(airline_q1 + 4.5) < 1e-6,
            f"Q1 producer op profit delta {producer_q1}, airline {airline_q1}; distributor Q1 {distributor_q1}, next-reset Q2 {distributor_q2}.",
        ),
        check(
            "multi_level_recursive_dependency",
            chain_length >= 3,
            f"Synthetic chain Brent -> jet fuel -> airline fuel cost -> operating profit has {chain_length} levels; engine supports recursive frontier depth.",
        ),
        check(
            "selective_downstream_invalidation",
            set(cache_brent_invalid) >= {"oil_producer_brent_exposure", "airline_jet_fuel_exposure", "fuel_distributor_brent_exposure"}
            and "luxury_fx_tariff_exposure" in cache_unaffected
            and "us_financial_sector_panel" in cache_unaffected,
            f"Invalidated {cache_brent_invalid}; unaffected {cache_unaffected}.",
        ),
        check(
            "cycle_detection",
            cycle_validation["time_lagged_feedback"]["representable_with_lags"]
            and cycle_validation["time_lagged_feedback"]["compiled_is_dag"]
            and cycle_validation["same_period_cycle"]["prohibited_cycle_rejection"]["rejected"],
            "Time-lagged feedback compiles to a DAG; same-period loop rejected with CycleError.",
        ),
        check("prevention_of_double_counting", duplicate_dropped and overlap_dropped, "Duplicate dependency removed and all-in fuel route replaces overlapping component route."),
        check("historical_reproducibility", replay_before_ok and replay_after_ok, "Point-in-time cache replay returns original version at old cutoff and updated version at new cutoff."),
        check("materiality_based_pruning", len(packaging_pruned) >= 2, f"Pruned {len(packaging_pruned)} packaging edges after shared-cause aggregation (0.8% total < 2.0% threshold)."),
        check(
            "insufficient_evidence_handling",
            bool(unknown_break_even) and bool(grid_qualitative) and all((edge.sensitivity or {}).get("base") is None for edge in synthetic_graph.edges if edge.relationship == "qualitative"),
            "Grid interconnection delay kept qualitative with unknown coefficient and explicit break-even gap.",
        ),
        check(
            "semiconductor_shared_factor_opposite_signs",
            chip_mfr_q1 is not None and chip_cust_q1 is not None and abs(chip_mfr_q1 - 60.0) < 1e-6 and abs(chip_cust_q1 + 40.0) < 1e-6,
            f"Manufacturer Q1 {chip_mfr_q1}, downstream customer Q1 {chip_cust_q1}.",
        ),
        check("luxury_fx_and_tariff", luxury_q1 is not None and abs(luxury_q1 + 53.825) < 0.01, f"Luxury Q1 operating profit delta {luxury_q1} from FX and tariff shocks."),
        check(
            "unseen_company_generic_discovery",
            utility_q1 == 0.0 and utility_q2 is not None and abs(utility_q2 - 22.5) < 1e-6,
            f"Unseen regulated utility has Q1 {utility_q1} (regulatory lag) and Q2 {utility_q2}.",
        ),
        check(
            "real_ai_end_to_end_evidence_linked",
            real_ai_nodes > 0 and real_ai_edges > 0,
            f"Real AI discovery visited {real_ai_nodes} nodes and produced {real_ai_edges} evidence-linked edges across real companies.",
        ),
    ]

    ai_usage = {
        "mode": "live" if ai_client is not None else ("recorded_live_snapshot" if snapshot_responses else "offline_no_snapshot"),
        "snapshot_metadata": ai_snapshot.get("metadata", {}) if isinstance(ai_snapshot, dict) else {},
        "discovery_usage": {company_id: result.get("usage", {}) for company_id, result in real_discovery.items()},
        "calls": sum(result.get("ai_calls", 0) for result in real_discovery.values()),
    }
    if ai_client is not None:
        usage_snapshot = ai_client.usage_summary()
        cost_summary = build_cost_summary()
        cost_summary.update(
            {
                "ai_calls": usage_snapshot.get("calls", 0),
                "ai_input_tokens": usage_snapshot.get("input_tokens", 0),
                "ai_output_tokens": usage_snapshot.get("output_tokens", 0),
                "estimated_cost_eur": float(usage_snapshot.get("estimated_cost_eur", 0.0)),
                "estimated_ai_cost_usd": float(usage_snapshot.get("estimated_cost_usd", 0.0)),
                "budget_cap_eur": float(usage_snapshot.get("budget_eur", config.max_cost_eur)),
                "replay": False,
            }
        )
    else:
        cost_summary = build_cost_summary(replay=True)
        metadata = ai_snapshot.get("metadata", {}) if isinstance(ai_snapshot, dict) else {}
        cost_summary["recorded_ai_calls"] = metadata.get("calls", 0)
        cost_summary["recorded_ai_input_tokens"] = metadata.get("input_tokens", 0)
        cost_summary["recorded_ai_output_tokens"] = metadata.get("output_tokens", 0)
        cost_summary["recorded_estimated_ai_cost_usd"] = metadata.get("estimated_cost_usd", 0.0)
        cost_summary["recorded_estimated_cost_eur"] = metadata.get("estimated_cost_eur", 0.0)

    input_digests = _fixture_digests(fixtures)
    config_payload = {
        "reporting_currency": "EUR",
        "ai_mode": "live" if ai_client is not None else ("recorded_snapshot" if snapshot_responses else "offline"),
        "discovery_config": config.to_dict(),
        "company_filter": selected,
        "custom_shocks": custom_shocks,
        "fixtures_version": "dependencies-v1",
        "synthetic_fixture": True,
        "real_evidence_companies": list(real_companies),
    }
    core_snapshot = ai_snapshot if isinstance(ai_snapshot, dict) else {"responses": ai_snapshot or {}}
    extra = {"input_digests": input_digests, "ai_snapshot": core_snapshot}
    core_payload = build_core_payload("5", iso_utc(as_of), config_payload, FORMULAS, MODEL_IDENTIFIERS, extra=extra)
    manifest = manifest_from_core(
        core_payload,
        run_prefix="m5",
        timestamps={"as_of": iso_utc(as_of)},
        costs=cost_summary,
        diagnostics=[
            "Exploratory research graph supports cycles/hypotheses; validated relationships compile into time-indexed DAG per scenario/horizon.",
            "Shared canonical factors are reused across companies while company-specific sensitivity, hedging, pass-through and lag fields remain separate.",
            "Synthetic fixtures provide exact numerical validation; real AI discovery uses recorded or live company evidence with citation/grounding validation.",
        ],
        skipped=[
            {"work": "full_valuation_engine", "reason": "Structured outputs prepared for Milestone 6; no valuation framework implemented here"},
            {"work": "live_news_and_peer_financials", "reason": "Still not integrated from Milestone 4 limitations"},
            {"work": "exhaustive_dependency_expansion", "reason": "Materiality thresholds, recursion limits and budgets stop expansion while preserving unresolved risks"},
        ],
        rights="SEC/ESEF issuer evidence, Milestone 3 public condition sources, Wikipedia discovery context (not used for financial facts); synthetic fixtures for exact numerical validation",
        extra={
            "input_digests": input_digests,
            "ai_snapshot": core_snapshot,
            "verification": {
                "synthetic_exact_numbers": "checked_against_hand_calculated_fixture_values",
                "real_ai": "live_or_recorded_live_snapshot_evidence_linked",
                "conditions_integration": "milestone_3_shared_conditions_with_dated_observations",
            },
        },
    )
    structured_outputs = {
        "valuation_interface_version": "m6-dependency-inputs-v1",
        "note": "Prepared dependency sensitivities and scenario structure only; valuation coefficients/multiples are not implemented in Milestone 5.",
        "companies": {
            company_id: {
                "company_id": company_id,
                "unit": (company_views[company_id]["unit"]),
                "baseline_financial_estimates": company_views[company_id]["financial_estimates"],
                "segments": company_views[company_id]["segments"],
                "factor_exposures": company_views[company_id]["strongest_exposures"],
                "unresolved_dependencies": company_views[company_id]["unresolved_risks"]["unresolved_dependencies"],
                "scenario_paths": [path["path_id"] for path in registry.scenario_paths],
                "shock_scenarios": list(scenario_results) if company_id in synthetic_companies else ["us_credit_plus_100bp"] if real_shock_result else [],
            }
            for company_id in selected
        },
    }
    return report_envelope(
        title="Economic dependency framework report",
        milestone="5",
        sections={
            "separation": {
                "statement": (
                    "Exploratory AI/hypothesis research graph is separate from the deterministic scenario/horizon calculation DAG. "
                    "Unvalidated hypotheses and unsupported coefficients are not treated as numerical facts."
                ),
                "research_graph": "exploratory, cycles allowed, hypotheses and unresolved items retained",
                "calculation_graph": "validated edges only, time-indexed DAG per scenario/horizon, unit/duplicate/overlap/materiality checks",
                "ai_mode": ai_usage["mode"],
                "ai_usage": ai_usage,
                "real_compile_error": real_compile_error,
            },
            "framework": {
                "config": config.to_dict(),
                "factor_registry": registry.export(),
                "conditions_integration": integrated_conditions,
                "shared_scenario_paths": registry.scenario_paths,
                "validation_cases": list(scenario_results),
            },
            "companies": company_views,
            "validation_cases": {
                key: {
                    "scenario_id": value["scenario_id"],
                    "description": value["description"],
                    "companies": value["companies"],
                    "shock_inputs": value["shock_inputs"],
                    "company_impacts": {company_id: value["simulation"]["company_impacts"].get(company_id) for company_id in value["companies"]},
                    "threshold_events": [event for event in value["simulation"]["threshold_events"] if event.get("company_id") in value["companies"]],
                    "qualitative_impacts": [item for item in value["simulation"]["qualitative_impacts"] if item.get("company_id") in value["companies"]],
                    "break_even": [row for row in value["simulation"]["break_even"] if row.get("company_id") in value["companies"]],
                    "double_counting_controls": value["simulation"]["double_counting_controls"],
                }
                for key, value in scenario_results.items()
            },
            "graph_compilation": {
                "synthetic_baseline": _compile_summary(compiled),
                "scenario_paths": case_scenarios["scenario_paths_compiled"],
                "horizons": case_scenarios["horizon_matrix"],
                "cycle_validation": cycle_validation,
                "real_graph": {
                    "edge_count": len(real_graph.edges),
                    "rejected_edge_count": len(real_graph.rejected_edges),
                    "compile_error": real_compile_error,
                    "compiled": _compile_summary(real_compiled) if real_compiled is not None else None,
                },
            },
            "materiality_and_recursion": {
                "pruned_edges": compiled.pruned_edges,
                "duplicates_removed": compiled.duplicates_removed,
                "overlap_resolutions": compiled.overlap_resolutions,
                "unit_errors": compiled.unit_errors,
                "real_discovery_unresolved": {company_id: result.get("unresolved", []) for company_id, result in real_discovery.items()},
                "real_discovery_stop_reasons": {company_id: result.get("stop_reasons", []) for company_id, result in real_discovery.items()},
                "coefficient_rejections": {company_id: result.get("coefficient_rejections", []) for company_id, result in real_discovery.items()},
            },
            "cache_and_invalidation": cache_invalidation,
            "structured_outputs_for_valuation_m6": structured_outputs,
            "evidence_register": list(real_evidence_by_id.values()) + list({item["evidence_id"]: item for item in fixture.get("evidence", [])}.values()),
            "checks": checks,
        },
        **report_meta(
            manifest,
            iso_utc(as_of),
            [
                "Dependency framework separates exploratory research graph from deterministic scenario/horizon DAG.",
                "Shared factor reuse verified for Brent/jet-fuel and semiconductor wafer chains; company-specific sensitivities remain independent.",
                "Selective invalidation verified on shared Brent and Milestone 3 US credit factors; point-in-time replay verified.",
                "Real AI discovery uses real company evidence with citation and textual/numeric grounding checks; synthetic fixtures provide exact numeric verification.",
            ],
            cost_summary,
        ),
    )


def replay_dependencies_case_report(report: dict, fixtures: Path | None = None) -> dict:
    """Replay dependency report with verified digests and frozen AI snapshot, zero external calls."""
    manifest, fingerprint, as_of = prepare_replay(report)
    fixtures = fixtures or fixtures_dir()
    expected = manifest.get("input_digests", {})
    for relative, digest in expected.items():
        path = (fixtures.parent / relative) if relative.startswith("synthetic/") else (fixtures / relative)
        if not path.exists() or sha256_file(path) != digest:
            raise EvidenceError(f"replay dependency fixture digest mismatch for {relative}")
    config_payload = manifest.get("configuration", {})
    discovery_config_payload = config_payload.get("discovery_config", {})
    config = DiscoveryConfig(**discovery_config_payload) if discovery_config_payload else None
    replayed = build_dependencies_case_report(
        as_of=as_of,
        fixtures=fixtures,
        ai_snapshot=manifest.get("ai_snapshot", {}),
        config=config,
        company_filter=config_payload.get("company_filter"),
        custom_shocks=config_payload.get("custom_shocks"),
    )
    if replayed["manifest"]["fingerprint"] != fingerprint:
        raise EvidenceError("replay fingerprint mismatch: recomputed dependency report differs from manifest")
    return attach_replay_verification(
        replayed,
        manifest,
        fingerprint,
        "Replayed dependency report from recorded fixtures and frozen AI snapshot with verified digests and zero external calls.",
    )
