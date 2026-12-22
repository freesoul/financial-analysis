"""Milestone 5.1: report builder and replay for autonomous real-evidence quantitative dependency research."""

from __future__ import annotations

# ruff: noqa: E501
# pylint: disable=line-too-long,duplicate-code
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
from ..config import fixtures_dir
from ..data.http import CachedHttpClient
from ..dependencies.estimation import METHOD_LABELS, DeterministicEstimator
from ..dependencies.graph import GraphCompiler, ResearchGraph
from ..dependencies.model import DiscoveryConfig
from ..dependencies.research import ResearchConfig
from ..dependencies.research_evaluation import (
    _company_research_view,
    _materiality_band,
    _peer_benchmark_assessment,
    _scenario_edge_materiality,
    _simulate_totals,
    _validate_real_report_checks,
)
from ..dependencies.research_workflow import (
    DEFAULT_M5_1_AS_OF,
    FORMULAS,
    MODEL_IDENTIFIERS,
    _build_entities,
    _curated_proposals,
    _fixture_digests,
    _initial_evidence,
    _load_json,
    _normalize_estimation_payload,
    _research_metadata_for_report,
    run_live_research_snapshot,
)
from ..dependencies.scenarios import evaluate_shared_scenarios
from ..errors import EvidenceError, ValidationError
from ..valuation.metrics import validate_metric_propagation
from .conditions_case import build_conditions_case_report


def build_dependencies_research_report(  # pylint: disable=too-many-locals,too-many-branches,too-many-statements
    *,
    as_of: datetime = DEFAULT_M5_1_AS_OF,
    fixtures: Path | None = None,
    ai_client: OpenAIClient | None = None,
    planner_snapshot: dict | None = None,
    estimator_snapshot: dict | None = None,
    research_snapshot: dict | None = None,
    snapshot_fixture: dict | None = None,
    config: ResearchConfig | None = None,
    company_filter: list[str] | None = None,
    save_snapshot_path: Path | None = None,
    save_evidence_path: Path | None = None,
    research_http: CachedHttpClient | None = None,
    development_usage_override: dict | None = None,
) -> dict:
    """Build the Milestone 5.1 real-world quantitative dependency research report."""
    if as_of.tzinfo is None:
        raise ValidationError("as_of requires explicit timezone")
    as_of = as_of.astimezone(UTC)
    fixtures = fixtures or fixtures_dir()
    config = config or ResearchConfig(max_requests=8, max_items_per_request=5, max_news_items=3, max_http_requests=14)
    live_mode = ai_client is not None and research_snapshot is None and snapshot_fixture is None
    if live_mode:
        snapshot, merged_evidence = run_live_research_snapshot(
            as_of=as_of,
            fixtures=fixtures,
            ai_client=ai_client,
            research_http=research_http,
            planner_snapshot=planner_snapshot,
            estimator_snapshot=estimator_snapshot,
            save_evidence_path=save_evidence_path,
            save_snapshot_path=save_snapshot_path,
        )
        evidence_payload = merged_evidence
        snapshot_payload = snapshot
    else:
        evidence_payload = research_snapshot or _load_json(fixtures / "dependencies" / "research_evidence.json")
        snapshot_payload = snapshot_fixture
        if snapshot_payload is None:
            snapshot_path = fixtures / "dependencies" / "research_ai_snapshot.json"
            snapshot_payload = _load_json(snapshot_path) if snapshot_path.exists() else {"planner": {}, "estimator": {}, "research_execution": {}, "metadata": {}}
    evidence = list(evidence_payload.get("evidence", []))
    series = evidence_payload.get("series", {})
    evidence_by_id = {record["evidence_id"]: record for record in evidence}
    conditions = build_conditions_case_report(as_of=as_of, fixtures=fixtures)
    registry, companies, nodes, entity_meta = _build_entities(fixtures, conditions, evidence, series, as_of)
    factor_ids = entity_meta["factor_ids"]
    graph = ResearchGraph()
    for factor in registry.factors():
        graph.add_node(
            {
                "node_id": factor.factor_id,
                "kind": "shared_factor",
                "name": factor.name,
                "unit": factor.unit,
                "description": factor.description,
                "factor_key": factor.key,
                "baseline_value": registry.latest_value(factor.factor_id),
            }
        )
    for node_list in nodes.values():
        for node in node_list:
            graph.add_node(node)
    estimator = DeterministicEstimator(registry, evidence_by_id, series, companies=companies, as_of=as_of)
    estimator_responses = snapshot_payload.get("estimator", {})
    estimation_ledger: dict[str, dict] = {}
    all_estimator_payloads: dict[str, dict] = {}
    for cid, company in companies.items():
        response_entry = estimator_responses.get(cid, {})
        payload = response_entry.get("payload", {}) if isinstance(response_entry, dict) else {}
        all_estimator_payloads[cid] = payload
        curated = _curated_proposals(cid, evidence)
        combined = list(payload.get("dependencies", []) or []) + curated
        valid_proposals, normalization_rejected = _normalize_estimation_payload(cid, {"dependencies": combined}, graph_nodes=nodes, registry=registry, factor_ids=factor_ids)
        result = estimator.estimate_many(company, valid_proposals)
        accepted_edges = []
        for outcome in result["accepted"]:
            edge = outcome.edge
            if edge is None:
                continue
            if edge.cause_id in registry.factor_ids() and edge.effect_id in registry.factor_ids():
                edge.company_id = "global"
                if not edge.financial_line or edge.financial_line == "quarterly":
                    edge.financial_line = "price_pass_through"
            if outcome.node and outcome.node["node_id"] not in registry.factor_ids():
                graph.add_node(outcome.node)
            graph.add_edge(edge)
            accepted_edges.append(edge)
        estimation_ledger[cid] = {
            "accepted_count": len(accepted_edges),
            "accepted_edge_ids": [edge.edge_id for edge in accepted_edges],
            "accepted_methods": {edge.edge_id: edge.estimation_method for edge in accepted_edges},
            "rejected": normalization_rejected + result["rejected"],
            "refusals": [outcome.edge.edge_id for outcome in result["accepted"] if outcome.refusal and outcome.edge],
            "outcome_count": len(result["outcomes"]),
        }
    # Evaluate shared scenarios.
    scenario_fixture = _load_json(fixtures / "dependencies" / "research_scenarios.json")
    compiler = GraphCompiler(registry, companies, DiscoveryConfig())
    scenario_results = evaluate_shared_scenarios(
        scenarios=scenario_fixture.get("scenarios", []),
        graph=graph,
        compiler=compiler,
        registry=registry,
        companies=companies,
        as_of=as_of,
        horizon=4,
    )
    graph_dict = graph.to_dict()
    edge_lookup = {edge.edge_id: edge for edge in graph.edges}
    benchmark = _peer_benchmark_assessment(evidence_by_id)
    initial = _initial_evidence(fixtures)
    research_meta = _research_metadata_for_report(evidence, series, snapshot_payload, fixtures)
    selected_companies = company_filter or list(companies)
    unknown = [cid for cid in selected_companies if cid not in companies]
    if unknown:
        raise ValidationError(f"unknown research company id(s): {', '.join(unknown)}")
    company_views = {}
    for cid in selected_companies:
        edge_impacts = _scenario_edge_materiality(scenario_results, cid, edge_lookup)
        company_views[cid] = _company_research_view(
            companies[cid],
            graph=graph,
            graph_dict=graph_dict,
            registry=registry,
            scenarios=scenario_results,
            edge_scenario_impacts=edge_impacts,
            evidence_by_id=evidence_by_id,
            initial_evidence_by_company=initial,
            estimation_ledger_entry=estimation_ledger.get(cid, {}),
            research_coverage=research_meta["per_company"].get(cid, {}),
            estimator_payload=all_estimator_payloads.get(cid, {}),
            benchmark=benchmark if cid == "dal" else None,
        )
    checks = _validate_real_report_checks(
        companies=companies,
        graph=graph,
        registry=registry,
        factor_ids=factor_ids,
        scenarios=scenario_results,
        estimation_ledger=estimation_ledger,
        research_meta=research_meta,
        evidence_by_id=evidence_by_id,
        scenario_fixture=scenario_fixture,
    )
    # Global materiality summary counts unique graph edges (including shared factor-to-factor models once).
    all_edge_impacts: dict[str, dict] = {}
    for cid in companies:
        all_edge_impacts[cid] = _scenario_edge_materiality(scenario_results, cid, edge_lookup)
    global_counts = {code: 0 for code in METHOD_LABELS}
    global_bands = {"high": 0, "medium": 0, "low": 0, "unquantified": 0}
    global_company_summary = {}
    for cid, company in companies.items():
        impacts = all_edge_impacts[cid]
        company_edges = [edge for edge in graph.edges if edge.company_id == cid]
        max_pcts = []
        for edge in company_edges:
            max_pct = 0.0
            any_q = False
            baseline = company.financial_estimates.get(edge.financial_line)
            for row in impacts.get(edge.edge_id, {}).values():
                if baseline not in (None, 0):
                    any_q = True
                    max_pct = max(max_pct, abs(row["total_delta"] / abs(float(baseline)) * 100.0))
            band = _materiality_band(max_pct) if any_q else "unquantified"
            global_bands[band] += 1
            max_pcts.append(max_pct)
        global_company_summary[cid] = {
            "method_counts": {k: sum(1 for e in company_edges if e.estimation_method.startswith(k + "_")) for k in METHOD_LABELS},
            "max_impact_pct": max(max_pcts, default=0.0),
        }
    for edge in graph.edges:
        code = edge.estimation_method[:1] if edge.estimation_method else ""
        if code in global_counts:
            global_counts[code] += 1
        if edge.company_id == "global":
            global_bands["unquantified"] += 1
    materiality_summary = {
        "total_accepted_dependencies": sum(global_counts.values()),
        "dependency_counts_by_method": global_counts,
        "quantified_A_B_C": sum(global_counts[code] for code in ("A", "B", "C")),
        "proxy_D": global_counts["D"],
        "assumption_E": global_counts["E"],
        "qualitative_F": global_counts["F"],
        "materiality_bands": global_bands,
        "by_company": global_company_summary,
        "note": "Dependency counts and estimated economic materiality are reported separately; scenario impact percentages are not additive across overlapping causal routes.",
    }
    snapshot_meta = snapshot_payload.get("metadata", {})
    snapshot_usage = snapshot_meta.get("snapshot_recorded_usage", {})
    development_usage = development_usage_override or snapshot_meta.get("global_development_usage", snapshot_usage)
    if ai_client is not None and live_mode:
        current_usage = ai_client.usage_summary()
        cost_summary = build_cost_summary()
        cost_summary.update(
            {
                "ai_calls": current_usage.get("calls", 0),
                "ai_input_tokens": current_usage.get("input_tokens", 0),
                "ai_output_tokens": current_usage.get("output_tokens", 0),
                "estimated_ai_cost_usd": float(current_usage.get("estimated_cost_usd", 0.0)),
                "estimated_cost_eur": float(current_usage.get("estimated_cost_eur", 0.0)),
                "budget_cap_eur": float(current_usage.get("budget_eur", 3.0)),
                "replay": False,
            }
        )
    else:
        cost_summary = build_cost_summary(replay=True)
        cost_summary.update(
            {
                "recorded_snapshot_ai_calls": snapshot_usage.get("calls", 0),
                "recorded_snapshot_input_tokens": snapshot_usage.get("input_tokens", 0),
                "recorded_snapshot_output_tokens": snapshot_usage.get("output_tokens", 0),
                "recorded_snapshot_cost_usd": snapshot_usage.get("estimated_cost_usd", 0.0),
                "recorded_snapshot_cost_eur": snapshot_usage.get("estimated_cost_eur", 0.0),
                "global_development_ai_calls": development_usage.get("calls", 0),
                "global_development_attempted_calls": development_usage.get("attempted_calls_including_failed", development_usage.get("calls", 0)),
                "global_development_failed_calls": development_usage.get("failed_or_timed_out_calls", 0),
                "global_development_input_tokens": development_usage.get("input_tokens", 0),
                "global_development_output_tokens": development_usage.get("output_tokens", 0),
                "global_development_cost_usd": development_usage.get("estimated_cost_usd", 0.0),
                "global_development_cost_eur": development_usage.get("estimated_cost_eur", 0.0),
                "milestone_budget_eur": 3.0,
                "budget_remaining_eur": 3.0 - float(development_usage.get("estimated_cost_eur", 0.0)),
                "external_sources_retrieved": len(research_meta.get("external_sources_actually_retrieved", [])),
                "http_cache_hits": int(research_meta.get("cache_reuse", {}).get("cache_hits", 0) or 0),
                "seed_http_cache_hits": int(research_meta.get("pre_acquired_seed_cache_reuse", {}).get("cache_hits", 0) or 0),
                "total_recorded_http_cache_hits": int(research_meta.get("cache_reuse", {}).get("cache_hits", 0) or 0)
                + int(research_meta.get("pre_acquired_seed_cache_reuse", {}).get("cache_hits", 0) or 0),
                "http_external_calls": int(research_meta.get("cache_reuse", {}).get("external_calls", 0) or 0),
                "ai_new_evidence_count": research_meta.get("ai_new_evidence_count", 0),
                "pre_acquired_seed_evidence_count": research_meta.get("pre_acquired_seed_evidence_count", 0),
            }
        )
    input_digests = _fixture_digests(fixtures)
    config_payload = {
        "reporting_currency": "EUR",
        "ai_mode": "live" if live_mode else "recorded_live_snapshot",
        "research_config": config.to_dict(),
        "company_filter": selected_companies,
        "fixtures_version": "m5_1-research-v1",
        "real_companies": sorted(companies),
    }
    extra = {"input_digests": input_digests, "research_snapshot": snapshot_payload}
    core_payload = build_core_payload("5.1", iso_utc(as_of), config_payload, FORMULAS, MODEL_IDENTIFIERS, extra=extra)
    manifest = manifest_from_core(
        core_payload,
        run_prefix="m5_1",
        timestamps={"as_of": iso_utc(as_of)},
        costs=cost_summary,
        diagnostics=[
            "AI research planner identifies missing information and requests allowlisted evidence routes; research executor acquires bounded, digest-addressed evidence with cache reuse.",
            "AI proposes estimation methods/formulas/cited inputs; deterministic engine validates each input against cited evidence, evaluates restricted formulas and recomputes statistics with safeguards.",
            "Shared scenario paths apply consistently to all companies; edge overrides/thresholds can change relationships within scenarios.",
            "Every quantitative edge exposes estimation method, evidence class, calculation audit, uncertainty, limitations and sources; qualitative refusals retain missing information and break-even gaps.",
        ],
        skipped=[
            {"work": "full_valuation_engine", "reason": "Milestone 6 not started; dependency/evidence outputs exposed for later valuation"},
            {"work": "exhaustive_dependency_expansion", "reason": "Materiality, uncertainty and research budget stop expansion while preserving additional information requests and refusals"},
            {"work": "live_news_as_quantitative_basis", "reason": "Public news RSS used as context only; numeric coefficients require filing/statistical evidence"},
        ],
        rights="SEC public filings (bounded excerpts), FRED/ALFRED public statistical series (internal research use), public RSS headline/snippet context with publisher links, issuer filings and Milestone 3 public condition sources",
        extra={
            "input_digests": input_digests,
            "research_snapshot": snapshot_payload,
            "verification": {
                "real_evidence_sources": research_meta.get("external_sources_actually_retrieved", [])[:60],
                "empirical_lookahead_guard": "vintage<=as_of; observations<=sample_end; chronological 70/30 split",
                "deterministic_audit": "all metrics recomputed by DeterministicEstimator offline",
            },
        },
    )
    structured_outputs = {
        "valuation_interface_version": "m6-dependency-research-v1",
        "note": "Prepared factor exposures, methods/audits, scenario paths and unresolved gaps only; no valuation framework implemented.",
        "companies": {
            cid: {
                "company_id": cid,
                "unit": view["unit"],
                "baseline_financial_estimates": view["financial_estimates"],
                "segments": view["segments"],
                "factor_exposures": [
                    {
                        "edge_id": e["edge_id"],
                        "factor_id": e["cause_id"],
                        "effect_node": e["effect_id"],
                        "financial_line": e["financial_line"],
                        "direction": e["direction"],
                        "sensitivity": e["sensitivity"],
                        "estimation_method": e["estimation_method"],
                        "evidence_class": e["evidence_class"],
                        "causal_status": e["causal_status"],
                        "uncertainty": e["uncertainty"],
                        "supporting_evidence_ids": e["supporting_evidence_ids"],
                        "supporting_calculation": e["calculation_audit"],
                        "limitations": e["estimation_limitations"],
                    }
                    for e in view["material_dependencies"]
                ],
                "scenario_impacts": {
                    scenario_id: {
                        "financial_estimates": data.get("financial_estimates", {}),
                        "operating_drivers": data.get("operating_drivers", {}),
                    }
                    for scenario_id, data in view["scenario_impacts"].items()
                },
                "unresolved_dependencies": view["unquantified_dependencies"],
                "missing_information": view["missing_information"],
            }
            for cid, view in company_views.items()
        },
    }
    limitations = [
        "Real AI-discovered quantitative edges rely on company disclosures; several exposures remain qualitative/refused because net pass-through, currency mix, or customs values are not disclosed.",
        "Empirical Brent-to-jet-fuel relationship is an observational calibration with structural-break and mix caveats; causal direction comes from refining mechanism, not statistical proof.",
        "Scenario numerical paths are explicit shared assumptions aligned to Milestone 3 scenario IDs, not management guidance or forecasts.",
        "Quarterly-period conversion divides annual flow disclosures by four; real-world intra-quarter timing and inventory lags are simplified.",
        "Comparable benchmark (UAL gallons) is a reasonableness check only; peer route mix, refinery integration and hedges differ.",
        "Third-party news is limited to bounded RSS headlines/snippets for context; it is not used as sole quantitative evidence; licensing prevents article-body storage.",
        "FRED vintage isolation uses analysis-date vintage with observation sample end 2025-12-31; revised historical vintages are not separately replayed.",
    ]
    return report_envelope(
        title="Real-world quantitative economic dependency research report",
        milestone="5.1",
        sections={
            "separation": {
                "statement": "AI discovers/requests evidence and proposes estimation methods; acquisition, evidence storage, formula arithmetic, empirical statistics, unit checks and scenario compilation are deterministic and independently testable. Statistical relationships are not auto-promoted to causal dependencies.",
                "ai_mode": "live" if live_mode else "recorded_live_snapshot",
                "model": snapshot_meta.get("model", "gpt-6.1-terra"),
                "snapshot_metadata": snapshot_meta,
                "method_hierarchy": METHOD_LABELS,
                "deterministic_gates": [
                    "citation IDs exist and cited text supports mechanism/numeric inputs (scale-aware)",
                    "restricted AST formulas; declared physical constants only; no invented constants",
                    "non-negative sensitivity magnitude; sign only in direction",
                    "empirical minimum sample, lag tests, spurious difference check, stability, structural break, seasonality, chronological out-of-sample, no look-ahead",
                    "causal_status remains not established for empirical observations",
                    "qualitative F never receives a coefficient",
                ],
            },
            "research": research_meta,
            "framework": {
                "config": config.to_dict(),
                "factor_registry": registry.export(),
                "conditions_integration": [
                    {"condition_id": item["condition_id"], "factor_id": item["factor_id"], "value": item["value"], "unit": item["unit"]}
                    for item in registry.integrate_conditions(conditions, as_of=as_of)
                ],
                "factor_ids": factor_ids,
                "entity_factor_observations": entity_meta["factor_observations"],
                "scenario_definitions": [
                    {
                        "scenario_id": scenario.get("scenario_id"),
                        "description": scenario.get("description"),
                        "basis": scenario.get("basis"),
                        "factor_path_count": len(scenario.get("factor_paths", [])),
                        "factor_paths": scenario.get("factor_paths", []),
                    }
                    for scenario in scenario_fixture.get("scenarios", [])
                ],
                "estimation_ledger": estimation_ledger,
                "graph_compilation": {
                    "node_count": len(graph.nodes),
                    "edge_count": len(graph.edges),
                    "rejected_edge_count": len(graph.rejected_edges),
                    "metric_consistency_issues": validate_metric_propagation(list(graph.edges), companies),
                },
            },
            "companies": company_views,
            "scenarios": {
                scenario_id: {
                    "scenario_id": scenario_id,
                    "description": result.get("description"),
                    "basis": result.get("basis"),
                    "factor_paths": result.get("factor_paths"),
                    "compiled_summary": result.get("compiled_summary"),
                    "company_totals": {cid: _simulate_totals(result.get("simulation", {}), cid) for cid in companies},
                    "qualitative_impacts": result.get("simulation", {}).get("qualitative_impacts", []),
                    "break_even": result.get("simulation", {}).get("break_even", []),
                    "threshold_events": result.get("simulation", {}).get("threshold_events", []),
                    "extrapolation_events": result.get("simulation", {}).get("extrapolation_events", []),
                    "empirical_model_usage": result.get("simulation", {}).get("empirical_model_usage", []),
                    "unmapped_factors": result.get("unmapped_factors"),
                }
                for scenario_id, result in scenario_results.items()
            },
            "empirical_models": [
                {
                    "edge_id": edge.edge_id,
                    "company_id": edge.company_id,
                    "cause_id": edge.cause_id,
                    "effect_id": edge.effect_id,
                    "method": edge.estimation_method,
                    "causal_status": edge.causal_status,
                    "audit": edge.calculation_audit.get("empirical", {}),
                    "formula": edge.calculation_audit.get("formula"),
                    "substituted_formula": edge.calculation_audit.get("substituted_formula"),
                    "limitations": edge.estimation_limitations,
                    "evidence_ids": edge.supporting_evidence_ids,
                }
                for edge in graph.edges
                if edge.estimation_method.startswith("C_")
            ],
            "comparable_benchmarks": [benchmark] if benchmark else [],
            "materiality_summary": materiality_summary,
            "validation_checks": checks,
            "structured_outputs_for_valuation_m6": structured_outputs,
            "evidence_register": evidence,
            "cost_and_cache": cost_summary,
            "limitations": limitations,
        },
        **report_meta(
            manifest,
            iso_utc(as_of),
            [
                "Autonomous research: AI-planned bounded requests acquire evidence beyond initial documents while reusing cached/public sources.",
                "Deterministic estimation hierarchy A-F verified; real XOM/DAL/TSMC quantitative transmissions, Ferrari justified refusals, shared Brent factor, empirical nonlinearity and scenarios.",
                "Full evidence/source/audit/cost/cache reporting included; no valuation templates implemented.",
            ],
            cost_summary,
        ),
    )


def replay_dependencies_research_report(report: dict, fixtures: Path | None = None) -> dict:
    """Replay Milestone 5.1 report deterministically from verified fixtures/frozen snapshot."""
    manifest, fingerprint, as_of = prepare_replay(report)
    fixtures = fixtures or fixtures_dir()
    for relative, digest in manifest.get("input_digests", {}).items():
        path = fixtures / relative
        if not path.exists() or sha256_file(path) != digest:
            raise EvidenceError(f"replay research fixture digest mismatch for {relative}")
    config_payload = manifest.get("configuration", {})
    rconfig_payload = config_payload.get("research_config", {})
    rconfig = ResearchConfig(**rconfig_payload) if rconfig_payload else None
    replayed = build_dependencies_research_report(
        as_of=as_of,
        fixtures=fixtures,
        snapshot_fixture=manifest.get("research_snapshot", {}),
        config=rconfig,
        company_filter=config_payload.get("company_filter"),
    )
    if replayed["manifest"]["fingerprint"] != fingerprint:
        raise EvidenceError("replay fingerprint mismatch: recomputed research report differs from manifest")
    return attach_replay_verification(
        replayed,
        manifest,
        fingerprint,
        "Replayed Milestone 5.1 research report from verified fixtures and frozen AI snapshot with deterministic estimation and zero external calls.",
    )
