"""Milestone 5.1 real-evidence entity/source setup and live research snapshot workflow."""

# ruff: noqa: E501
# pylint: disable=line-too-long,duplicate-code

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime
from pathlib import Path

from ..ai.provider import provenance_from_usage
from ..artifacts import file_digests, iso_utc
from ..artifacts import load_json as _load_json
from ..cases.conditions_case import build_conditions_case_report
from ..company.ai import OpenAIClient
from ..config import env, sec_user_agent
from ..data.http import CachedHttpClient
from ..dependencies.agent import plan_research, propose_estimates, validate_research_plan
from ..dependencies.estimation import normalize_method
from ..dependencies.factors import EconomicFactorRegistry, FactorKey
from ..dependencies.model import CompanyBusinessMap
from ..dependencies.research import ResearchConfig, ResearchExecutor, load_research_catalog
from ..errors import ValidationError
from ..resources import data_json

DEFAULT_M5_1_AS_OF = datetime(2026, 12, 22, 12, 0, 0, tzinfo=UTC)

FORMULAS = {
    "quantitative_estimation": "AI proposes methods/formulas/cited inputs; deterministic engine verifies each non-assumption input against cited evidence, evaluates restricted AST formula, and recomputes low/base/high",
    "empirical_safeguards": "chronological sample only; min observations; lag candidates; level-vs-difference spurious check; split-half and structural-break stability; seasonal residual/month-demeaned check; chronological 70/30 out-of-sample; causal status not established",
    "period_conversion": "model periods are quarters; annual disclosed/derived flows divide by quarters_per_year in formula; price pass-through relationships remain contemporaneous",
    "scenario_paths": "shared scenario factor paths use relative_pct/delta/level per quarter; scenario overrides may change sensitivity, pass-through, hedge, lag, duration, thresholds or deactivate a relationship",
    "research_grounding": "new evidence requires source URL, retrieval/available timestamps, digest, locator, rights and bounded text; AI may only request allowlisted routes and catalog identities",
}
MODEL_IDENTIFIERS = {
    "research_workflow": "autonomous-real-dependency-research-v1",
    "estimation_hierarchy": "m5_1-estimation-A-F-v1",
    "empirical_engine": "deterministic-empirical-safeguards-v1",
    "scenario_engine": "shared-scenario-path-v1",
    "research_planner_prompt": "research-planner-v1",
    "estimation_planner_prompt": "quantitative-estimator-v1",
}

# Pure-data tables live in data/dependencies/dependency_workflow_tables.json.
_WORKFLOW_TABLES_DATA = data_json("dependencies/dependency_workflow_tables.json")
REAL_FACTOR_KEYS = _WORKFLOW_TABLES_DATA["REAL_FACTOR_KEYS"]
NODE_DEFS = _WORKFLOW_TABLES_DATA["NODE_DEFS"]
COMPANY_DEFS = _WORKFLOW_TABLES_DATA["COMPANY_DEFS"]

PEER_IDS = {"dal": "ual"}


def _fixture_digests(fixtures: Path) -> dict:
    paths = [
        fixtures / "dependencies" / "research_catalog.json",
        fixtures / "dependencies" / "research_evidence.json",
        fixtures / "dependencies" / "research_ai_snapshot.json",
        fixtures / "dependencies" / "research_scenarios.json",
        fixtures / "company_intelligence" / "companies.json",
        fixtures / "company_intelligence" / "salesforce_facts.json",
        fixtures / "statements" / "ferrari_esef_2025.json",
    ]
    paths.extend(sorted((fixtures / "conditions").glob("*.json")))
    return file_digests(paths, root=fixtures)


def _find_evidence_ids(evidence: list[dict], company_id: str, terms: list[str], *, limit: int = 12) -> list[str]:
    matches = []
    for record in evidence:
        if record.get("company_id") not in (company_id, "global", None):
            continue
        text = (record.get("text") or "").lower()
        if any(term.lower() in text for term in terms):
            matches.append(record["evidence_id"])
            if len(matches) >= limit:
                break
    if not matches:
        matches = [record["evidence_id"] for record in evidence if record.get("company_id") == company_id][:limit]
    return matches


def _initial_evidence(fixtures: Path) -> dict[str, list[dict]]:
    """Initial evidence supplied before autonomous research: only M4 company excerpts for Ferrari/Salesforce."""
    path = fixtures / "company_intelligence" / "companies.json"
    if not path.exists():
        return {cid: [] for cid in COMPANY_DEFS}
    payload = _load_json(path)
    evidence_by_company = {cid: [] for cid in COMPANY_DEFS}
    for record in payload.get("evidence", []):
        cid = record.get("company_id")
        if cid in ("ferrari", "salesforce"):
            evidence_by_company[cid].append(
                {
                    "evidence_id": record["evidence_id"],
                    "company_id": cid,
                    "kind": record.get("kind", "filing_excerpt"),
                    "publisher": "issuer filing",
                    "locator": record.get("locator", ""),
                    "available_at": record.get("available_at", ""),
                    "text": record.get("text", ""),
                    "numeric_use_allowed": True,
                }
            )
    return evidence_by_company


def _build_entities(  # pylint: disable=unused-argument
    fixtures: Path,
    conditions: dict,
    evidence: list[dict],
    series: dict[str, dict],
    as_of: datetime,
) -> tuple[EconomicFactorRegistry, dict[str, CompanyBusinessMap], dict[str, list[dict]], dict[str, dict]]:
    """Build shared factor registry, company maps, nodes and factor observations from acquired evidence."""
    registry = EconomicFactorRegistry()
    registry.integrate_conditions(conditions, as_of=as_of)
    evidence_by_id = {record["evidence_id"]: record for record in evidence}

    def _series_latest(series_id: str) -> tuple[float | None, str | None]:
        payload = series.get(series_id)
        if not payload or not payload.get("observations"):
            return None, None
        latest = payload["observations"][-1]["value"]
        try:
            return float(latest), payload.get("evidence_id")
        except (TypeError, ValueError):
            return None, payload.get("evidence_id")

    brent_value, brent_ev = _series_latest("DCOILBRENTEU")
    jet_per_gal, jet_ev = _series_latest("DJFUELUSGULF")
    eur_value, eur_ev = _series_latest("DEXUSEU")
    twd_value, twd_ev = _series_latest("DEXTAUS")
    twi_value, twi_ev = _series_latest("DTWEXBGS")
    jet_value = float(jet_per_gal) * 42.0 if jet_per_gal is not None else None
    spread_value = (jet_value - brent_value) if (jet_value is not None and brent_value is not None) else None

    observations = {
        "brent": (brent_value, [brent_ev] if brent_ev else [], "FRED DCOILBRENTEU latest 2025-12-31, USD/bbl"),
        "jet_fuel": (jet_value, [jet_ev] if jet_ev else [], "FRED DJFUELUSGULF latest 2025-12-31 converted from USD/gallon x 42 gallons/barrel"),
        "jet_crack": (spread_value, [brent_ev, jet_ev] if brent_ev and jet_ev else [], "Derived jet minus Brent from FRED series; no independent crack-spread forecast"),
        "eur_usd": (eur_value, [eur_ev] if eur_ev else [], "FRED DEXUSEU latest 2025-12-31 USD per EUR"),
        "twd_usd": (twd_value, [twd_ev] if twd_ev else [], "FRED DEXTAUS latest 2025-12-31 TWD per USD"),
        "usd_twi": (twi_value, [twi_ev] if twi_ev else [], "FRED DTWEXBGS latest 2025-12-31 broad nominal USD index"),
        "tariff": (15.0, _find_evidence_ids(evidence, "ferrari", ["tariff level applicable", "15%"]), "Ferrari 20-F: overall tariff level applicable to imported automobiles 15% from Aug 1 2025"),
        "ferrari_shipments": (
            13640.0 / 4.0,
            _find_evidence_ids(evidence, "ferrari", ["13,640"]),
            "Quarterly equivalent of Ferrari 20-F disclosed 13,640 annual car shipments (13,640 / 4); four modeled quarters reconcile to the disclosed annual total",
        ),
        "semivol": (0.0, _find_evidence_ids(evidence, "tsmc", ["capacity utilization", "wafer"]), "Scenario change factor; zero baseline is an explicit assumption"),
        "semcapex": (0.0, _find_evidence_ids(evidence, "tsmc", ["capital expenditure", "capex"]), "Scenario change factor; zero baseline is an explicit assumption"),
        "topcust": (0.0, _find_evidence_ids(evidence, "tsmc", ["ten largest customers", "19 percent"]), "Scenario change factor; zero baseline is an explicit assumption"),
        "swdemand": (0.0, _find_evidence_ids(evidence, "salesforce", ["demand", "subscription"]), "Scenario change factor; zero baseline is an explicit assumption"),
    }
    factor_defs = {
        "brent": ("Brent crude spot price", "commodity"),
        "jet_fuel": ("Jet fuel all-in price (USD/bbl)", "commodity"),
        "jet_crack": ("Jet fuel crack spread", "commodity"),
        "eur_usd": ("EUR/USD spot rate", "fx"),
        "twd_usd": ("USD/TWD spot rate", "fx"),
        "usd_twi": ("USD broad trade-weighted index", "fx"),
        "tariff": ("US tariff on EU luxury automobiles", "trade_policy"),
        "ferrari_shipments": ("Ferrari quarterly car shipments (annual/4)", "company_operating"),
        "semivol": ("Semiconductor capacity utilization / volume change", "demand"),
        "semcapex": ("Semiconductor capex cycle change", "investment"),
        "topcust": ("Top foundry customer demand change", "customer_demand"),
        "swdemand": ("Enterprise software demand growth change", "demand"),
    }
    factor_ids: dict[str, str] = {}
    for ref, key in REAL_FACTOR_KEYS.items():
        name, category = factor_defs[ref]
        factor_id, _ = registry.propose(key, name=name, description=f"Milestone 5.1 shared factor: {name}", category=category, origin="m5_1_real_evidence")
        factor_ids[ref] = factor_id
        value, evids, note = observations[ref]
        if value is not None:
            registry.add_observation(
                factor_id,
                version="research-v1",
                available_at=iso_utc(as_of),
                value=float(value),
                kind="actual" if ref not in ("semivol", "semcapex", "topcust", "swdemand") else "assumption",
                evidence_ids=[eid for eid in evids if eid],
                source={"provider": "milestone_5_1_research", "note": note, "period_basis": "quarterly"},
                notes=note,
            )

    companies: dict[str, CompanyBusinessMap] = {}
    graph_nodes: dict[str, list[dict]] = {}
    for cid, definition in COMPANY_DEFS.items():
        company_evidence_ids = _find_evidence_ids(evidence, cid, definition.get("evidence_terms", []), limit=24)
        company_evidence = [evidence_by_id[eid] for eid in company_evidence_ids if eid in evidence_by_id]
        segment_evidence_ids = []
        for seg in definition.get("segments", []):
            if seg.get("share") is not None:
                segment_evidence_ids.extend(_find_evidence_ids(evidence, cid, [seg["name"].split()[0]], limit=2))
        companies[cid] = CompanyBusinessMap(
            company_id=cid,
            name=definition["name"],
            reporting_currency=definition["reporting_currency"],
            unit=definition["unit"],
            region=definition["region"],
            sector_id=definition["sector_id"],
            financial_estimates=dict(definition["financial_estimates"]),
            segments=copy.deepcopy(definition["segments"]),
            evidence_ids=sorted(set(company_evidence_ids + segment_evidence_ids)),
            evidence=company_evidence,
            notes=definition["notes"],
        )
        nodes = []
        for node in NODE_DEFS[cid]:
            enriched = {**node, "company_id": cid, "evidence_ids": _find_evidence_ids(evidence, cid, definition.get("evidence_terms", []), limit=6)}
            nodes.append(enriched)
        graph_nodes[cid] = nodes

    meta = {
        "factor_ids": factor_ids,
        "factor_observations": {ref: {"value": values[0], "evidence_ids": values[1], "note": values[2]} for ref, values in observations.items()},
    }
    return registry, companies, graph_nodes, meta


def _allowed_nodes_for_prompt(company_id: str, graph_nodes: dict[str, list[dict]], registry: EconomicFactorRegistry, factor_ids: dict[str, str]) -> list[dict]:
    rows = []
    for node in graph_nodes[company_id]:
        rows.append(
            {
                "node_id": node["node_id"],
                "kind": node.get("kind"),
                "unit": node["unit"],
                "financial_line": node.get("financial_line"),
                "baseline_value": node.get("baseline_value"),
                "name": node.get("name"),
            }
        )
    for ref, fid in factor_ids.items():
        factor = registry.factor(fid)
        rows.append({"node_id": fid, "kind": "shared_factor", "unit": factor.unit, "financial_line": None, "baseline_value": registry.latest_value(fid), "name": factor.name, "factor_ref": ref})
    # Allow all registered factors (including Milestone 3 condition factors) as effect nodes only for factor-to-factor links where needed.
    existing_ids = {row["node_id"] for row in rows}
    for factor in registry.factors():
        if factor.factor_id not in existing_ids:
            rows.append(
                {"node_id": factor.factor_id, "kind": "shared_factor", "unit": factor.unit, "financial_line": None, "baseline_value": registry.latest_value(factor.factor_id), "name": factor.name}
            )
    return rows


def _existing_factors_for_prompt(registry: EconomicFactorRegistry) -> list[dict]:
    return [
        {
            "factor_id": factor.factor_id,
            "name": factor.name,
            "key": factor.key,
            "unit": factor.unit,
            "baseline": registry.latest_value(factor.factor_id),
            "category": factor.category,
            "is_shared": factor.is_shared,
        }
        for factor in registry.factors()
    ]


def _core_match_existing_factor(proposal: dict, registry: EconomicFactorRegistry) -> str | None:
    """Match a proposed factor key to an existing factor by core economic identity (# subject/metric/geography/unit/currency)."""
    if proposal.get("existing_factor_id"):
        try:
            return registry.factor(str(proposal["existing_factor_id"])).factor_id
        except ValidationError:
            pass
    key = proposal.get("cause_factor_key") or proposal.get("factor_key")
    if not isinstance(key, dict):
        return None
    try:
        candidate = FactorKey.from_dict(key).normalized()
    except ValidationError:
        return None
    for factor in registry.factors():
        try:
            existing = FactorKey.from_dict(factor.key).normalized()
        except ValidationError:
            continue
        if (
            candidate.subject == existing.subject
            and candidate.metric == existing.metric
            and candidate.geography == existing.geography
            and candidate.unit.lower() == existing.unit.lower()
            and candidate.currency.lower() == existing.currency.lower()
        ):
            return factor.factor_id
    return None


def _allowed_node_ids(company_id: str, graph_nodes: dict[str, list[dict]], registry: EconomicFactorRegistry, factor_ids: dict[str, str]) -> set[str]:
    ids = {node["node_id"] for node in graph_nodes.get(company_id, [])}
    ids.update(factor_ids.values())
    ids.update(factor.factor_id for factor in registry.factors())
    return ids


def _normalize_estimation_payload(
    company_id: str,
    payload: dict,
    *,
    graph_nodes: dict[str, list[dict]],
    registry: EconomicFactorRegistry,
    factor_ids: dict[str, str],
) -> tuple[list[dict], list[dict]]:
    """Normalise node/factor references to allowed canonical IDs and record rejected proposals."""
    allowed = _allowed_node_ids(company_id, graph_nodes, registry, factor_ids)
    dependencies = payload.get("dependencies") if isinstance(payload.get("dependencies"), list) else []
    valid: list[dict] = []
    rejected: list[dict] = []
    for index, raw in enumerate(dependencies):
        if not isinstance(raw, dict):
            rejected.append({"index": index, "reason": "dependency_not_object"})
            continue
        proposal = copy.deepcopy(raw)
        try:
            normalize_method(proposal.get("estimation_method") or proposal.get("method") or "")
        except ValidationError as exc:
            rejected.append({"index": index, "dependency_id": proposal.get("dependency_id"), "errors": [str(exc)]})
            continue
        effect_node = str(proposal.get("effect_node") or "").strip()
        if effect_node.startswith("company."):
            effect_node = f"{company_id}.{effect_node.split('.', 1)[1]}"
        if effect_node not in allowed:
            rejected.append({"index": index, "dependency_id": proposal.get("dependency_id"), "errors": [f"effect_node_not_allowed:{effect_node}"]})
            continue
        proposal["effect_node"] = effect_node
        cause_node_id = proposal.get("cause_node_id")
        if cause_node_id:
            cause_node_id = str(cause_node_id)
            if cause_node_id.startswith("company."):
                cause_node_id = f"{company_id}.{cause_node_id.split('.', 1)[1]}"
            if cause_node_id not in allowed:
                rejected.append({"index": index, "dependency_id": proposal.get("dependency_id"), "errors": [f"cause_node_id_not_allowed:{cause_node_id}"]})
                continue
            proposal["cause_node_id"] = cause_node_id
        else:
            matched = _core_match_existing_factor(proposal, registry)
            if matched:
                if proposal.get("existing_factor_id") and proposal.get("existing_factor_id") != matched:
                    proposal["factor_reuse_note"] = f"normalized_from_{proposal.get('existing_factor_id')}_to_{matched}"
                proposal["existing_factor_id"] = matched
                proposal.pop("cause_factor_key", None)
        if proposal.get("existing_factor_id") and proposal["existing_factor_id"] not in registry.factor_ids():
            proposal.pop("existing_factor_id", None)
        valid.append(proposal)
    return valid, rejected


CURATED_FERRARI_SHIPMENT_PROPOSAL = {
    "dependency_id": "ferrari_shipment_volume_to_revenue",
    "factor_name": "Ferrari quarterly car shipments",
    "effect_node": "ferrari.revenue",
    "effect_unit": "EUR_m",
    "financial_line": "revenue",
    "mechanism": "Cars and spare parts revenue includes both new-car shipment economics and spare-parts/aftermarket revenue; treat only a disclosed-data-anchored share of segment revenue as shipment-linked and convert disclosed annual revenue per car to quarterly revenue sensitivity without dividing the per-shipment ratio by four.",
    "direction": "positive",
    "estimation_method": "E_explicit_assumption_range",
    "formula": "cars_spare_revenue_eur_m * shipment_linked_revenue_share / annual_shipments_count",
    "inputs": [
        {"name": "cars_spare_revenue_eur_m", "base": 6005.0, "unit": "EUR_m", "evidence_ids": [], "assumption": False},
        {"name": "annual_shipments_count", "base": 13640.0, "unit": "count", "evidence_ids": [], "assumption": False},
        {
            "name": "shipment_linked_revenue_share",
            "low": 0.5,
            "base": 0.75,
            "high": 1.0,
            "unit": "fraction",
            "evidence_ids": [],
            "assumption": True,
            "source": "explicit_assumption",
            "note": "Spare-parts/aftermarket revenue is inside the combined cars and spare parts line and is not separated in the acquired excerpt; 100% is an upper bound, 75% illustrative base, 50% downside assumed non-shipment-linked share.",
        },
    ],
    "assumptions": [
        "Cars and spare parts revenue includes spare parts/aftermarket; shipment-linked revenue share is not disclosed and is treated as an explicit 50%-100% assumption range with 75% base.",
        "Shipment volume factor is quarterly flow (annual 13,640 / 4 = 3,410 per quarter); revenue per shipment is annual revenue / annual shipments and is not divided by four.",
    ],
    "evidence_ids": [],
    "confidence": "low",
    "causal_status": "explicit assumption range anchored on disclosed segment revenue and annual shipments; spare-parts contamination not separable in evidence",
    "limitations": [
        "Cars and spare parts revenue (EUR 6,005m) includes spare parts/aftermarket revenue; dividing total segment revenue by shipments overstates pure new-vehicle revenue per shipment unless adjusted. 100% shipment-linked is an upper bound; base/downside shares are explicit assumptions.",
        "Annual disclosed revenue and shipments are converted to a quarterly shipment flow (13,640/4 = 3,410 units/quarter) for the quarterly model; revenue per shipment (EUR_m per car) is applied directly to quarterly shipment changes, not divided by four again.",
        "Excludes sponsorship/commercial/brand revenue and assumes constant model/region/mix; price/mix and FX are separate.",
    ],
    "missing_information": ["Disclosed separation of new-car revenue versus spare-parts/aftermarket revenue within the Cars and spare parts segment"],
    "materiality": {"potential_impact_pct_operating_profit": 4.5, "criticality": "high", "uncertainty": 0.5},
    "research_origin": "curated_deterministic_derivation_after_ai_refusal_gap",
}


def _curated_proposals(company_id: str, evidence: list[dict]) -> list[dict]:
    if company_id != "ferrari":
        return []
    cars_ids = _find_evidence_ids(evidence, "ferrari", ["6,005"], limit=3) or _find_evidence_ids(evidence, "ferrari", ["Cars and spare parts"], limit=3)
    ship_ids = _find_evidence_ids(evidence, "ferrari", ["13,640"], limit=2)
    proposal = copy.deepcopy(CURATED_FERRARI_SHIPMENT_PROPOSAL)
    proposal["cause_factor_key"] = REAL_FACTOR_KEYS["ferrari_shipments"]
    for item in proposal["inputs"]:
        item["evidence_ids"] = sorted(set(cars_ids if item["name"].startswith("cars") else ship_ids)) or _find_evidence_ids(evidence, "ferrari", ["6,005", "13,640"], limit=5)
    proposal["evidence_ids"] = sorted(set(cars_ids + ship_ids))[:6]
    return [proposal]


def _assemble_research_snapshot(
    *,
    as_of: datetime,
    fixtures: Path,
    planner_plans: dict,
    estimator_responses: dict,
    merged_evidence: dict,
    extra_usage: dict | None = None,
    model: str = "gpt-6.1-terra",
    provider: str | None = None,
) -> dict:
    """Assemble the frozen AI/research snapshot used for deterministic offline replay."""
    usage_calls = []
    for entry in planner_plans.values():
        call = entry.get("call")
        if call:
            usage_calls.append(call)
    for entry in estimator_responses.values():
        call = entry.get("call")
        if call:
            usage_calls.append(call)
    total_usage = {
        "calls": len(usage_calls),
        "input_tokens": sum(int(call.get("input_tokens", 0)) for call in usage_calls),
        "output_tokens": sum(int(call.get("output_tokens", 0)) for call in usage_calls),
        "estimated_cost_usd": sum(float(call.get("estimated_cost_usd", 0.0)) for call in usage_calls),
        "estimated_cost_eur": sum(float(call.get("estimated_cost_eur", 0.0)) for call in usage_calls),
        "call_records": usage_calls,
    }
    _provenance = provenance_from_usage({"call_records": usage_calls})
    metadata = {
        "generated_at": json.loads((fixtures / "dependencies" / "research_evidence.json").read_text()).get("recorded_at")
        if (fixtures / "dependencies" / "research_evidence.json").exists()
        else iso_utc(as_of),
        "provider": _provenance["provider"] or provider,
        "model": _provenance["model"] or model,
        "providers": _provenance["providers"] or ([provider] if provider else []),
        "models": _provenance["models"] or ([model] if model else []),
        "snapshot_recorded_usage": total_usage,
        "global_development_usage": extra_usage or total_usage,
        "budget_eur": 3.0,
        "research_config": ResearchConfig().to_dict(),
        "prompt_versions": {
            "research_planner": MODEL_IDENTIFIERS["research_planner_prompt"],
            "estimation_planner": MODEL_IDENTIFIERS["estimation_planner_prompt"],
        },
        "note": "Estimator proposals for XOM/Ferrari/Salesforce captured in live run attempt 3; DAL/TSMC captured in final live retry. Earlier development attempts and totals are reported separately in PROGRESS/final notes. All arithmetic is re-performed deterministically offline.",
    }
    return {
        "snapshot_version": 1,
        "as_of": iso_utc(as_of),
        "metadata": metadata,
        "planner": {
            cid: {
                "raw_assessment": entry.get("raw_assessment", entry.get("plan", {}).get("assessment", {})),
                "plan": entry.get("plan", {}),
                "rejected_requests": entry.get("rejected_requests", []),
                "call": entry.get("call", {}),
            }
            for cid, entry in planner_plans.items()
        },
        "estimator": {cid: {"payload": entry.get("payload", {}), "call": entry.get("call", {}), "mode": entry.get("mode", "live")} for cid, entry in estimator_responses.items()},
        "research_execution": {
            "initial_evidence_ids": merged_evidence.get("initial_evidence_ids", {}),
            "initial_evidence_counts": merged_evidence.get("initial_evidence_counts", {}),
            "ai_research_ledger": merged_evidence.get("ai_research_ledger", {}),
            "cache_reuse": merged_evidence.get("cache_reuse", {}),
            "sources_retrieved": merged_evidence.get("sources_retrieved", []),
            "existing_evidence_count": merged_evidence.get("existing_evidence_count", 0),
            "ai_new_evidence_count": merged_evidence.get("ai_new_evidence_count", 0),
            "ai_execution_rejected_requests": merged_evidence.get("ai_execution_rejected_requests", []),
        },
    }


def _seed_cache_reuse(fixtures: Path) -> dict:
    """Load pre-acquired seed cache reuse metadata if the seed fixture exists."""
    seed_path = fixtures / "dependencies" / "research_seed_evidence.json"
    return json.loads(seed_path.read_text()).get("cache_reuse", {}) if seed_path.exists() else {}


def _research_metadata_for_report(evidence: list[dict], series: dict, snapshot: dict, fixtures: Path) -> dict:
    execution = snapshot.get("research_execution", {})
    initial = _initial_evidence(fixtures)
    per_company = {}
    plans = snapshot.get("planner", {})
    estimator = snapshot.get("estimator", {})
    for cid in COMPANY_DEFS:
        plan_entry = plans.get(cid, {})
        ledger_entry = execution.get("ai_research_ledger", {}).get(cid, {})
        estimator_entry = estimator.get(cid, {})
        assessment = plan_entry.get("plan", {}).get("assessment", {})
        requests = plan_entry.get("plan", {}).get("research_requests", [])
        additional = estimator_entry.get("payload", {}).get("additional_research_needed", [])
        per_company[cid] = {
            "initial_evidence_ids": sorted(record["evidence_id"] for record in initial.get(cid, [])),
            "initial_evidence_count": len(initial.get(cid, [])),
            "planner_assessment": assessment,
            "planner_requests": [
                {
                    "request_id": req.get("request_id"),
                    "route": req.get("source_route"),
                    "forms": req.get("forms", []),
                    "series_ids": req.get("series_ids", []),
                    "query_terms": req.get("query_terms", []),
                    "reason": req.get("reason"),
                    "priority": req.get("priority"),
                    "max_items": req.get("max_items"),
                }
                for req in requests
            ],
            "planner_rejected_requests": plan_entry.get("rejected_requests", []),
            "research_stop_conditions": plan_entry.get("plan", {}).get("stop_conditions", []),
            "execution_ledger": ledger_entry.get("ledger", []),
            "execution_rejected_requests": ledger_entry.get("rejected_requests", []) + execution.get("ai_execution_rejected_requests", []),
            "new_evidence_ids": [eid for row in ledger_entry.get("ledger", []) for eid in row.get("evidence_ids", [])],
            "sources_retrieved": ledger_entry.get("sources_retrieved", []),
            "cache_reuse": ledger_entry.get("cache_reuse", {}),
            "additional_information_worth_acquiring": additional,
        }
    return {
        "mode": "recorded_live_snapshot",
        "initial_evidence_counts": {cid: len(initial.get(cid, [])) for cid in COMPANY_DEFS},
        "pre_acquired_seed_evidence_count": execution.get("existing_evidence_count", 0),
        "ai_new_evidence_count": execution.get("ai_new_evidence_count", 0),
        "cache_reuse": execution.get("cache_reuse", {}),
        "sources_retrieved": execution.get("sources_retrieved", []),
        "source_record_count": len(evidence),
        "series_retrieved": {
            sid: {
                "observations": len(payload.get("observations", [])),
                "coverage": [payload["observations"][0]["date"], payload["observations"][-1]["date"]] if payload.get("observations") else [],
                "provenance": payload.get("provenance", {}),
                "evidence_id": payload.get("evidence_id"),
            }
            for sid, payload in sorted(series.items())
        },
        "per_company": per_company,
        "external_sources_actually_retrieved": sorted({record["source_url"] for record in evidence if record.get("source_url")}),
        "sources_by_provider": {
            provider: sum(1 for record in evidence if record.get("provider") == provider) for provider in sorted({record.get("provider") for record in evidence if record.get("provider")})
        },
        "pre_acquired_seed_cache_reuse": _seed_cache_reuse(fixtures),
        "total_evidence_records": len(evidence),
    }


def run_live_research_snapshot(
    *,
    as_of: datetime,
    fixtures: Path,
    ai_client: OpenAIClient,
    research_http: CachedHttpClient | None = None,
    planner_snapshot: dict | None = None,
    estimator_snapshot: dict | None = None,
    save_evidence_path: Path | None = None,
    save_snapshot_path: Path | None = None,
    model: str = "gpt-6.1-terra",
) -> tuple[dict, dict]:
    """Run (or assemble from recorded planner/estimator payloads) the live research+estimation snapshot."""
    catalog = load_research_catalog(fixtures)
    conditions = build_conditions_case_report(as_of=as_of, fixtures=fixtures)
    rconfig = ResearchConfig(max_requests=8, max_items_per_request=5, max_news_items=3, max_http_requests=14)
    seed_path = fixtures / "dependencies" / "research_seed_evidence.json"
    seed = _load_json(seed_path) if seed_path.exists() else {"evidence": [], "series": {}}
    initial = _initial_evidence(fixtures)
    gaps = {
        "xom": ["Disclosed oil/gas price sensitivity to Upstream earnings", "Production volumes and tax cross-check", "Latest annual filing and earnings release"],
        "dal": ["Disclosed jet fuel price sensitivity and gallons consumed", "Fuel expense/revenue/operating income baselines and hedging", "Comparable airline fuel metric"],
        "tsmc": ["Disclosed USD/TWD FX sensitivity", "Revenue/operating margin/cost structure, shipments, customer concentration, capex plan", "USD/TWD baseline"],
        "ferrari": ["US tariff rate/timing and US share of shipments/cars revenue", "FX exposure/hedging and net sensitivity gaps", "Revenue/EBIT/shipment baselines"],
        "salesforce": ["FX impact on revenue/RPO and geographic revenue mix", "Subscription revenue/cost structure and operating leverage", "Contract/RPO timing"],
    }
    planner_outputs: dict[str, dict] = {}
    research_ledger: dict[str, dict] = {}
    executor = ResearchExecutor(
        research_http or CachedHttpClient(cache_dir=Path(".cache/invest/http"), user_agent=sec_user_agent(), min_interval_seconds=0.15),
        fred_api_key=env("FRED_API_KEY"),
        config=rconfig,
        conditions_report=conditions,
        existing_evidence=seed.get("evidence", []),
    )
    merged_evidence = {record["evidence_id"]: record for record in seed.get("evidence", [])}
    merged_series = dict(seed.get("series", {}))
    new_ids: list[str] = []
    calls: list[dict] = []
    for cid, definition in COMPANY_DEFS.items():
        company = {
            "company_id": cid,
            "name": definition["name"],
            "reporting_currency": definition["reporting_currency"],
            "region": definition["region"],
            "sector_id": definition["sector_id"],
            "peer_ids": [PEER_IDS[cid]] if cid in PEER_IDS else [],
            "notes": "Initial evidence is intentionally limited; identify missing quantitative evidence and economic justification.",
        }
        if planner_snapshot and cid in planner_snapshot:
            raw_plan = planner_snapshot[cid]
            plan_payload = raw_plan.get("plan", raw_plan)
            validated_plan, rejected = validate_research_plan(plan_payload, cid, catalog, rconfig)
            call = raw_plan.get("call") or {"role": f"research_planner:{cid}", "ok": True, "error": "recorded_planner_snapshot"}
            plan_entry = {
                "company_id": cid,
                "mode": "recorded_snapshot",
                "plan": validated_plan,
                "raw_assessment": plan_payload.get("assessment", {}),
                "rejected_requests": rejected,
                "call": call,
            }
        else:
            plan_entry = plan_research(ai_client, company=company, company_id=cid, catalog=catalog, initial_evidence=initial.get(cid, []), config=rconfig, gaps=gaps.get(cid))
            calls.append(plan_entry.get("call", {}))
        planner_outputs[cid] = plan_entry
        execution = executor.execute(plan_entry["plan"].get("research_requests", []), catalog, as_of=as_of, company_id=cid)
        for record in execution.get("evidence", []):
            if record["evidence_id"] not in merged_evidence:
                merged_evidence[record["evidence_id"]] = record
                new_ids.append(record["evidence_id"])
        merged_series.update(execution.get("series", {}))
        research_ledger[cid] = {
            "ledger": execution.get("ledger", []),
            "rejected_requests": execution.get("rejected_requests", []),
            "new_evidence_ids": [record["evidence_id"] for record in execution.get("evidence", []) if record["evidence_id"] in set(new_ids)],
            "sources_retrieved": execution.get("sources_retrieved", []),
            "cache_reuse": execution.get("cache_reuse", {}),
        }
    merged = {
        "snapshot_version": 1,
        "as_of": iso_utc(as_of),
        "recorded_at": iso_utc(as_of),
        "evidence": list(merged_evidence.values()),
        "series": merged_series,
        "ai_research_ledger": research_ledger,
        "cache_reuse": {
            key: sum(int(entry.get("cache_reuse", {}).get(key, 0) or 0) for entry in research_ledger.values())
            for key in ("http_requests", "external_calls", "cache_hits", "deduplicated_requests", "errors")
        },
        "sources_retrieved": sorted({record["source_url"] for record in merged_evidence.values() if record.get("source_url")}),
        "existing_evidence_count": len(seed.get("evidence", [])),
        "ai_new_evidence_count": len(new_ids),
        "initial_evidence_ids": {cid: sorted(r["evidence_id"] for r in initial.get(cid, [])) for cid in COMPANY_DEFS},
        "initial_evidence_counts": {cid: len(initial.get(cid, [])) for cid in COMPANY_DEFS},
        "ai_execution_rejected_requests": [],
    }
    merged["cache_reuse"]["estimated_cost_eur"] = 0.0
    registry, companies, nodes, meta = _build_entities(fixtures, conditions, merged["evidence"], merged["series"], as_of)
    selected_ids = set(meta["factor_ids"].values()) | {f.factor_id for f in registry.factors() if "ten_year_real_yield" in f.factor_id}
    existing_factors = [item for item in _existing_factors_for_prompt(registry) if item["factor_id"] in selected_ids]
    estimator_outputs: dict[str, dict] = {}
    for cid, company in companies.items():
        allowed = [n for n in _allowed_nodes_for_prompt(cid, nodes, registry, meta["factor_ids"]) if n["node_id"] in selected_ids or n["node_id"].startswith(cid + ".")]
        plan_ctx = {"plan": planner_outputs[cid]["plan"], "ledger": research_ledger[cid]["ledger"]}
        if estimator_snapshot and cid in estimator_snapshot:
            raw = estimator_snapshot[cid]
            if "payload" in raw:
                estimator_outputs[cid] = raw
            else:
                estimator_outputs[cid] = {
                    "company_id": cid,
                    "mode": "recorded_snapshot",
                    "payload": raw,
                    "call": {"role": f"estimation_planner:{cid}", "ok": True, "error": "recorded_estimator_snapshot"},
                    "evidence_considered": len(merged["evidence"]),
                }
        else:
            estimator_outputs[cid] = propose_estimates(
                ai_client,
                company=company.to_dict(),
                company_id=cid,
                catalog=catalog,
                evidence=merged["evidence"],
                series=merged["series"],
                research_plan=plan_ctx,
                existing_factors=existing_factors,
                allowed_nodes=allowed,
                snapshot=None,
            )
            calls.append(estimator_outputs[cid].get("call", {}))
    if save_evidence_path is not None:
        save_evidence_path.parent.mkdir(parents=True, exist_ok=True)
        save_evidence_path.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
    snapshot = _assemble_research_snapshot(
        as_of=as_of,
        fixtures=fixtures,
        planner_plans=planner_outputs,
        estimator_responses=estimator_outputs,
        merged_evidence=merged,
        model=getattr(ai_client, "model", None) or model,
        provider=getattr(ai_client, "provider", None),
    )
    if save_snapshot_path is not None:
        save_snapshot_path.parent.mkdir(parents=True, exist_ok=True)
        save_snapshot_path.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return snapshot, merged
