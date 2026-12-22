# pylint: disable=too-many-nested-blocks
# ruff: noqa: E501
# pylint: disable=duplicate-code,line-too-long
"""Generic recursive economic dependency research integrated with shared scenarios and valuation schedules."""

from __future__ import annotations

import contextlib
import re
from datetime import datetime
from pathlib import Path

from ..config import fixtures_dir
from ..dependencies.agent import propose_estimates
from ..dependencies.direction import direction_components, infer_economic_direction, operating_profit_effect
from ..dependencies.estimation import DeterministicEstimator
from ..dependencies.factors import EconomicFactorRegistry, FactorKey
from ..dependencies.graph import GraphCompiler, ResearchGraph
from ..dependencies.model import CompanyBusinessMap, DiscoveryConfig
from ..dependencies.research_workflow import _normalize_estimation_payload
from ..dependencies.scenarios import evaluate_shared_scenarios
from ..errors import ProviderError, ValidationError
from ..valuation.forecasting import dependency_adjustment_schedule
from .disclosed_sensitivities import disclosed_proposals_for_company
from .evidence import EVIDENCE_KIND_PRIORITY, FRED_SERIES_ALLOWED, run_planner_round

SERIES_FACTOR_MAP = {
    "DCOILBRENTEU": {"subject": "Brent crude", "metric": "price", "geography": "global", "grade": "dated", "unit": "USD_per_bbl", "currency": "USD", "basis": "spot", "time_bucket": "quarterly"},
    "DEXUSEU": {"subject": "EUR USD FX", "metric": "spot rate", "geography": "global", "grade": "standard", "unit": "USD_per_EUR", "currency": "USD", "basis": "spot", "time_bucket": "quarterly"},
    "DEXTAUS": {"subject": "TWD USD FX", "metric": "spot rate", "geography": "taiwan", "grade": "standard", "unit": "TWD_per_USD", "currency": "TWD", "basis": "spot", "time_bucket": "quarterly"},
    "DTWEXBGS": {
        "subject": "USD broad trade-weighted index",
        "metric": "level",
        "geography": "global",
        "grade": "broad",
        "unit": "index",
        "currency": "none",
        "basis": "level",
        "time_bucket": "quarterly",
    },
    "DFII10": {
        "subject": "us ten year real yield",
        "metric": "level",
        "geography": "united states",
        "grade": "standard",
        "unit": "percent",
        "currency": "none",
        "basis": "real",
        "time_bucket": "daily",
    },
    "DGS10": {
        "subject": "us ten year treasury yield",
        "metric": "level",
        "geography": "united states",
        "grade": "standard",
        "unit": "percent",
        "currency": "none",
        "basis": "nominal",
        "time_bucket": "daily",
    },
    "BAMLH0A0HYM2": {
        "subject": "us high yield credit spread",
        "metric": "oas",
        "geography": "united states",
        "grade": "standard",
        "unit": "percent",
        "currency": "none",
        "basis": "spread",
        "time_bucket": "daily",
    },
}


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
    return ordered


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


def _attach_dependency_lifecycle(accepted_edges, dependency_rows, scenario_results, schedules_by_shared, extra_superseded_by=None):  # pylint: disable=too-many-nested-blocks,too-many-locals,too-many-branches
    """Add explicit discovered/validated/quantified/compiled/statement/valuation lifecycle to rows.

    ``affects_valuation`` is initially set from whether a non-zero simulated financial-line delta
    reaches a non-zero dependency schedule line. The orchestrator refines it with the actual
    valuation scenario audit so generic overlays are never counted as dependency transmission.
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
    compiled_rows = []
    for edge in accepted_edges:
        row = row_by_id.get(edge.edge_id)
        if row is None:
            continue
        active_scenarios = []
        statement_scenarios = []
        valuation_candidate_scenarios = []
        max_abs_delta = 0.0
        for scenario_id, scenario in scenario_results.items():
            summary = scenario.get("compiled_summary") or {}
            active_ids = set(summary.get("active_edge_ids") or [])
            if edge.edge_id in active_ids:
                active_scenarios.append(scenario_id)
            for contribution in scenario.get("simulation", {}).get("edge_contributions", []):
                if contribution.get("edge_id") != edge.edge_id:
                    continue
                for period in contribution.get("periods", []):
                    values = [abs(float(period.get(key, 0.0))) for key in ("delta_base", "delta_low", "delta_high")]
                    peak = max(values) if values else 0.0
                    max_abs_delta = max(max_abs_delta, peak)
                    if peak > 1e-12:
                        if scenario_id not in statement_scenarios:
                            statement_scenarios.append(scenario_id)
                        schedule = schedules_by_shared.get(scenario_id) or {}
                        line = schedule.get("lines", {}).get(edge.financial_line) or {}
                        if any(abs(float(v)) > 1e-12 for v in (line.get("values") or [])) and scenario_id not in valuation_candidate_scenarios:
                            valuation_candidate_scenarios.append(scenario_id)
                        break
        quantified = isinstance(edge.sensitivity, dict) and edge.sensitivity.get("base") is not None
        row["direction_status"] = edge.direction_status
        row["direction_components"] = direction_components(edge.direction, edge.direction_status, edge.effect_id, edge.financial_line)
        row["reported_direction"] = edge.reported_direction
        row["direction_basis"] = edge.direction_basis
        row["quantified"] = bool(quantified)
        row["lifecycle"] = {
            "discovered": True,
            "validated": True,
            "quantified": bool(quantified),
            "compiled_active": bool(active_scenarios),
            "compiled_active_scenarios": sorted(active_scenarios),
            "affects_financial_statements": bool(statement_scenarios),
            "affects_financial_statements_scenarios": sorted(statement_scenarios),
            "affects_valuation": bool(valuation_candidate_scenarios),
            "affects_valuation_scenarios": sorted(valuation_candidate_scenarios),
            "affects_valuation_basis": "dependency_schedule_only_candidate_pending_valuation_audit",
            "max_abs_quarterly_delta_reported_currency_m": max_abs_delta,
            "superseded_by_edge_id": superseded_by.get(edge.edge_id),
            "superseded_edge_ids": sorted(kept_supersedes.get(edge.edge_id, [])),
            "compile_role": "superseded_by_quantitative_refinement" if edge.edge_id in superseded_by else ("active_compiled_edge" if active_scenarios else "validated_not_compiled"),
        }
        compiled_rows.append(row)
    return compiled_rows


def run_generic_dependency_research(  # pylint: disable=too-many-locals,too-many-branches,too-many-statements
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
) -> dict:
    """Run recursive M5.1-style research for an unseen company and build valuation schedules."""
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
    for node in company_nodes:
        graph.add_node(node)
    estimator = DeterministicEstimator(registry, evidence_by_id, series, companies={company_id: company}, as_of=as_of)
    last_plan = planned_rounds[-1] if planned_rounds else {}
    try:
        propose_response = propose_estimates(
            ai_client,
            company={
                "company_id": company_id,
                "name": company.name,
                "reporting_currency": reporting_currency,
                "unit": unit,
                "financial_estimates": company.financial_estimates,
                "segments": [],
                "material_driver_candidates": candidate_factor_hints,
            },
            company_id=company_id,
            catalog=acquisition["catalog"],
            evidence=model_evidence,
            series=series,
            research_plan=last_plan,
            existing_factors=[{"factor_id": f.factor_id, "name": f.name, "key": f.key, "unit": f.unit, "baseline": registry.latest_value(f.factor_id)} for f in registry.factors()],
            allowed_nodes=_allowed_nodes(company_id, company_nodes, registry),
        )
    except (ProviderError, ValidationError, ValueError, KeyError, OSError) as exc:
        propose_response = {
            "company_id": company_id,
            "mode": "error",
            "payload": {"dependencies": [], "refusals": [], "additional_research_needed": []},
            "call": {"role": f"estimation_planner:{company_id}", "ok": False, "error": f"{type(exc).__name__}: {exc}"},
        }
    payload = propose_response.get("payload") or {}
    raw_dependencies = payload.get("dependencies") if isinstance(payload.get("dependencies"), list) else []
    disclosed_evidence_map = {record["evidence_id"]: record for record in acquisition["evidence"] if record.get("evidence_id")}
    disclosed_proposals = disclosed_proposals_for_company(
        company_id,
        unit,
        reporting_currency,
        (disclosed_sensitivities or {}).get("sensitivities") or [],
        disclosed_evidence_map,
        registry=registry,
    )
    disclosed_proposal_diagnostics = {
        "sensitivity_count": len((disclosed_sensitivities or {}).get("sensitivities") or []),
        "evidence_ids_present": [item.get("evidence_id") for item in (disclosed_sensitivities or {}).get("sensitivities") or [] if item.get("evidence_id") in disclosed_evidence_map],
        "unit": unit,
        "reporting_currency": reporting_currency,
        "proposal_count": len(disclosed_proposals),
        "registry_factor_ids_count": len(registry.factor_ids()),
    }
    if disclosed_proposals:
        raw_dependencies = disclosed_proposals + raw_dependencies
        payload = {**payload, "dependencies": raw_dependencies, "prepended_disclosed_sensitivity_proposals": [item["dependency_id"] for item in disclosed_proposals]}
    valid_proposals, normalization_rejected = _normalize_estimation_payload(
        company_id, {"dependencies": raw_dependencies}, graph_nodes={company_id: company_nodes}, registry=registry, factor_ids=registry_factor_ids
    )
    # Recursive follow-up if estimator explicitly requests additional research and rounds remain.
    additional_research_needed = [str(item) for item in (payload.get("additional_research_needed") or []) if str(item).strip()]
    if additional_research_needed and len(planned_rounds) < max_planner_rounds:
        try:
            extra_round = run_planner_round(ai_client=ai_client, acquisition=acquisition, gaps=additional_research_needed, depth=depth, round_index=len(planned_rounds) + 1)
            extra_round["trigger"] = "estimator_additional_research_needed"
            planned_rounds.append(extra_round)
            evidence = sorted(acquisition["evidence"], key=lambda record: EVIDENCE_KIND_PRIORITY.get(record.get("kind"), 9))
            acquisition["evidence"] = evidence
            evidence_by_id = {record["evidence_id"]: record for record in evidence}
            model_evidence = _model_evidence(evidence, company_id)
            estimator = DeterministicEstimator(registry, evidence_by_id, series, companies={company_id: company}, as_of=as_of)
            # Re-run estimator after recursive evidence acquisition.
            propose_response = propose_estimates(
                ai_client,
                company={
                    "company_id": company_id,
                    "name": company.name,
                    "reporting_currency": reporting_currency,
                    "unit": unit,
                    "financial_estimates": company.financial_estimates,
                    "segments": [],
                    "material_driver_candidates": candidate_factor_hints,
                },
                company_id=company_id,
                catalog=acquisition["catalog"],
                evidence=model_evidence,
                series=series,
                research_plan=extra_round,
                existing_factors=[{"factor_id": f.factor_id, "name": f.name, "key": f.key, "unit": f.unit, "baseline": registry.latest_value(f.factor_id)} for f in registry.factors()],
                allowed_nodes=_allowed_nodes(company_id, company_nodes, registry),
            )
            payload = propose_response.get("payload") or payload
            raw_dependencies = payload.get("dependencies") if isinstance(payload.get("dependencies"), list) else []
            valid_proposals, normalization_rejected = _normalize_estimation_payload(
                company_id, {"dependencies": raw_dependencies}, graph_nodes={company_id: company_nodes}, registry=registry, factor_ids=registry_factor_ids
            )
        except (ProviderError, ValidationError, ValueError, KeyError, OSError) as exc:
            planned_rounds.append({"round": len(planned_rounds) + 1, "trigger": "estimator_additional_research_needed", "error": f"{type(exc).__name__}: {exc}", "new_evidence_count": 0})
    result = estimator.estimate_many(company, valid_proposals)
    # If the rigorous first pass proposed only qualitative/refused relationships, request explicit
    # wide assumption-range edges (method E) for material plausible exposures; arithmetic remains deterministic.
    quantitative_probe = [item for item in result.get("accepted", []) if item.edge is not None and item.edge.sensitivity and item.edge.sensitivity.get("base") not in (None, 0)]
    assumption_fallback_used = False
    fallback_attempt = None
    if not quantitative_probe:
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
                    "material_driver_candidates": candidate_factor_hints,
                },
                company_id=company_id,
                catalog=acquisition["catalog"],
                evidence=model_evidence,
                series=series,
                research_plan={"plan": {"assessment": {}}, "ledger": []},
                existing_factors=[{"factor_id": f.factor_id, "name": f.name, "key": f.key, "unit": f.unit, "baseline": registry.latest_value(f.factor_id)} for f in registry.factors()],
                allowed_nodes=_allowed_nodes(company_id, company_nodes, registry),
                assumption_fallback=True,
            )
            fb_payload = fallback_response.get("payload") or {}
            fb_deps = fb_payload.get("dependencies") if isinstance(fb_payload.get("dependencies"), list) else []
            fb_valid, fb_rejected = _normalize_estimation_payload(company_id, {"dependencies": fb_deps}, graph_nodes={company_id: company_nodes}, registry=registry, factor_ids=registry_factor_ids)
            fb_result = estimator.estimate_many(company, fb_valid)
            fb_quant = [item for item in fb_result.get("accepted", []) if item.edge is not None and item.edge.sensitivity and item.edge.sensitivity.get("base") not in (None, 0)]
            deterministic_used = False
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
    schedules_by_shared = {}
    for scenario_id, scenario in scenario_results.items():
        if scenario_id == "baseline":
            continue
        schedule = dependency_adjustment_schedule(scenario.get("simulation", {}), company_id, horizon=valuation_horizon, duration_years=1, fade_years=1)
        schedules_by_shared[scenario_id] = schedule
    # Isolated single-factor scenarios for end-to-end numerical transmission checks.
    isolated_defs = {}
    quant_factor_ids = {edge.cause_id for edge in accepted_edges if isinstance(edge.sensitivity, dict) and edge.sensitivity.get("base") is not None}
    for scenario in scenarios_fixture:
        for path in scenario.get("factor_paths") or []:
            key = path.get("factor_key")
            if not isinstance(key, dict):
                continue
            try:
                canonical = FactorKey.from_dict(key).normalized().canonical_id
            except ValidationError:
                continue
            target_id = path.get("factor_id") if path.get("factor_id") in quant_factor_ids else canonical
            if target_id in quant_factor_ids and target_id not in isolated_defs:
                isolated_defs[target_id] = {
                    "scenario_id": "ISOLATED_" + re.sub(r"[^A-Za-z0-9_]+", "_", str(target_id)).upper(),
                    "description": f"Isolated single-factor shock for {target_id}; all other factors and generic overlays held constant.",
                    "basis": "isolated_shared_factor_verification",
                    "factor_paths": [path],
                }
    isolated_simulations = {}
    if isolated_defs:
        isolated_results = evaluate_shared_scenarios(
            scenarios=list(isolated_defs.values()),
            graph=graph,
            compiler=compiler,
            registry=registry,
            companies={company_id: company},
            as_of=as_of,
            horizon=horizon_quarters,
        )
        for factor_id, scenario_def in isolated_defs.items():
            scenario_id = scenario_def["scenario_id"]
            result_row = isolated_results.get(scenario_id)
            if not result_row:
                continue
            schedule = dependency_adjustment_schedule(result_row.get("simulation", {}), company_id, horizon=valuation_horizon, duration_years=1, fade_years=1)
            isolated_simulations[factor_id] = {
                "factor_id": factor_id,
                "scenario_id": scenario_id,
                "description": scenario_def["description"],
                "factor_shocks": result_row.get("factor_shocks"),
                "compiled_summary": result_row.get("compiled_summary"),
                "simulation": result_row.get("simulation"),
                "schedule_reporting_currency": schedule,
            }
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
    dependency_rows = _attach_dependency_lifecycle(accepted_edges, dependency_rows, scenario_results, schedules_by_shared, extra_superseded_by=superseded_by_disclosed)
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
        "quantitative_factor_reuse_ids": sorted({edge.cause_id for edge in accepted_edges if edge.cause_id in registry.factor_ids() and edge.sensitivity and edge.sensitivity.get("base") is not None}),
    }
    return {
        "company_map": company.to_dict(),
        "graph": graph.to_dict(),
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
