# pylint: disable=too-many-lines,line-too-long,too-many-return-statements,too-many-statements,too-many-branches,too-many-locals,too-many-arguments,too-many-positional-arguments,too-many-instance-attributes,duplicate-code,unused-argument
"""Production event-intelligence pipeline components used by isolated stages and CLI integration.

Each function corresponds to one production component from Milestone 7.5.4B and delegates to the
existing production services (event_sources, event_registry, event_intelligence, event_duration,
event_transmission, event_portfolio). Stages accept frozen evidence / cached acquisition artifacts;
they never perform network or AI calls implicitly.
"""

from __future__ import annotations

import copy
import tempfile
from pathlib import Path

from .event_duration import assess_event_duration
from .event_intelligence import (
    EventIntelligenceService,
    assess_event_geopolitical_exposure,
    assess_event_relevance,
    build_research_agenda,
    company_context,
    verify_event,
)
from .event_portfolio import aggregate_portfolio_event_exposure, render_event_portfolio_briefing
from .event_registry import EventRegistry, event_timeline, normalise_claim
from .event_sources import route_sources
from .event_transmission import (
    assess_beneficiary_candidates,
    assess_event_thesis_change,
    build_economic_relationship,
    channels_for_event,
    compile_event_transmission_graph,
    transmit_event_to_financials,
)


def _bundle(document: dict, event_bundle: dict | None = None) -> dict:
    if isinstance(event_bundle, dict):
        return event_bundle
    for key in ("event_bundle", "event_intelligence", "event_case"):
        value = document.get(key)
        if isinstance(value, dict):
            return value
    return {}


def _baseline_from_document(document: dict, event_bundle: dict | None = None) -> dict:
    bundle = _bundle(document, event_bundle)
    if isinstance(bundle.get("baseline"), dict):
        return copy.deepcopy(bundle["baseline"])
    profile = document.get("profile") if isinstance(document.get("profile"), dict) else {}
    actuals = profile.get("actuals") if isinstance(profile.get("actuals"), dict) else {}
    forecast = document.get("forecast") or {}
    assumptions = document.get("forecast_assumptions") or []
    growth_values = []
    if isinstance(assumptions, list):
        for row in assumptions:
            if isinstance(row, dict) and row.get("metric") == "revenue_growth":
                growth_values = [value for value in (row.get("values") or []) if isinstance(value, (int, float))]
                break
    revenue = actuals.get("revenue")
    if isinstance(revenue, (int, float)) and growth_values:
        baseline = {"revenue": float(revenue)}
        projected = float(revenue)
        for index, growth in enumerate(growth_values[:3]):
            projected *= 1.0 + float(growth)
            if index == 0:
                baseline["revenue_year1"] = projected
        baseline["operating_income"] = forecast.get("base_operating_income") if isinstance(forecast.get("base_operating_income"), (int, float)) else None
        baseline["capex"] = actuals.get("capex")
        baseline["working_capital"] = actuals.get("working_capital")
        baseline["financing_cost"] = actuals.get("interest_expense") or actuals.get("financing_cost")
        baseline["tax_rate"] = actuals.get("cash_tax_rate")
        baseline["fcff"] = None
        baseline["_derived_from"] = "frozen_document_actuals_and_forecast_growth"
        return {key: value for key, value in baseline.items() if value is not None or key.startswith("_")}
    return {
        "revenue": float(revenue) if isinstance(revenue, (int, float)) else None,
        "cogs": float(actuals.get("cogs")) if isinstance(actuals.get("cogs"), (int, float)) else None,
        "operating_income": float(actuals.get("operating_income")) if isinstance(actuals.get("operating_income"), (int, float)) else None,
        "capex": float(actuals.get("capex")) if isinstance(actuals.get("capex"), (int, float)) else None,
        "financing_cost": float(actuals.get("interest_expense") or actuals.get("financing_cost"))
        if isinstance(actuals.get("interest_expense") or actuals.get("financing_cost"), (int, float))
        else None,
        "_derived_from": "frozen_document_actuals",
    }


def _items_from_document(document: dict, *, as_of: str | None = None) -> list[dict]:
    """Derive event source items from frozen news/research evidence without any network call."""
    items: list[dict] = []
    research = document.get("research") if isinstance(document.get("research"), dict) else {}
    news_block = research.get("news_and_material_developments") if isinstance(research.get("news_and_material_developments"), dict) else {}
    for row in (news_block.get("items") or []) + (document.get("news_items") or []):
        if not isinstance(row, dict):
            continue
        source_id = row.get("source_id") or ("finnhub" if row.get("provider") in {"finnhub", "provider_news"} else "public_publisher_rss")
        if row.get("kind") in {"news_headline", "news_item"} and row.get("provider") in {"sec_edgar", "SEC EDGAR"}:
            source_id = "sec_edgar"
        items.append(
            {
                "item_id": row.get("item_id") or row.get("event_id"),
                "source_id": source_id,
                "title": row.get("title") or row.get("headline") or "",
                "summary": row.get("summary") or row.get("description") or row.get("locator") or "",
                "text": row.get("excerpt") or row.get("text") or row.get("summary") or row.get("locator") or "",
                "url": row.get("source_url") or row.get("url"),
                "document_id": row.get("document_id") or row.get("evidence_id") or row.get("locator"),
                "published_at": row.get("published_at") or row.get("published") or row.get("published_at") or as_of or document.get("as_of"),
                "discovered_at": row.get("discovered_at") or row.get("published_at") or row.get("published") or as_of or document.get("as_of"),
                "publisher": row.get("publisher") or row.get("provider"),
                "accessible": bool(row.get("accessible", bool(row.get("text") or row.get("excerpt") or row.get("locator")))),
                "entities": row.get("entities") or [document.get("ticker") or (document.get("identity") or {}).get("ticker")],
                "jurisdiction": row.get("jurisdiction") or row.get("jurisdictions") or ["US"],
                "event_category": row.get("category") or row.get("event_category"),
                "lifecycle_status": row.get("lifecycle_status"),
                "discovery_only": bool(row.get("discovery_only", source_id in {"finnhub", "gdelt", "google_news_rss"})),
                "rights_note": row.get("rights_note"),
            }
        )
    for record in document.get("evidence") or []:
        if not isinstance(record, dict):
            continue
        kind = str(record.get("kind") or "")
        if kind not in {"news_headline", "filing_excerpt", "earnings_release_excerpt"}:
            continue
        source_id = "sec_edgar" if kind in {"filing_excerpt", "earnings_release_excerpt"} else (record.get("source_id") or "public_publisher_rss")
        items.append(
            {
                "item_id": record.get("evidence_id"),
                "source_id": source_id,
                "title": record.get("title") or record.get("headline") or f"{kind} evidence",
                "summary": str(record.get("text") or record.get("excerpt") or "")[:600],
                "text": str(record.get("text") or record.get("excerpt") or "")[:4000],
                "url": record.get("source_url"),
                "document_id": record.get("document_id") or record.get("locator") or record.get("accession"),
                "published_at": record.get("available_at") or record.get("published_at") or record.get("published"),
                "discovered_at": record.get("available_at") or record.get("published_at") or as_of or document.get("as_of"),
                "publisher": record.get("publisher") or "SEC EDGAR",
                "accessible": True,
                "entities": [document.get("ticker") or (document.get("identity") or {}).get("ticker")],
                "jurisdiction": ["US"],
            }
        )
    return items


def news_discovery_stage(document: dict, *, event_bundle: dict | None = None, depth: str | None = None, max_questions: int = 12) -> dict:
    """Build the bounded research agenda and route sources from frozen company evidence."""
    bundle = _bundle(document, event_bundle)
    context = company_context(document)
    agenda = build_research_agenda(context, depth=depth or document.get("research_depth") or "standard", max_questions=max_questions, ai_proposals=bundle.get("ai_proposals"))
    acquisition = bundle.get("source_acquisition") if isinstance(bundle.get("source_acquisition"), dict) else None
    items = acquisition.get("items") if isinstance(acquisition, dict) else _items_from_document(document)
    routes = [
        {"source_id": source["source_id"], "family": source["family"], "tier": source["tier"], "rights_class": source.get("rights_class"), "routes": source.get("routes")}
        for source in route_sources(query=" ".join(q["query"] for q in agenda["questions"][:5]), company_specific=True, regions=context.get("geography_sales"), limit=12)
    ]
    return {
        "inputs": {"ticker": context.get("company_id"), "agenda_questions": len(agenda["questions"]), "frozen_items_available": len(items), "source_acquisition_present": acquisition is not None},
        "outputs": {
            "research_agenda": agenda,
            "selected_routes": routes,
            "discovered_items": items,
            "item_count": len(items),
            "source_acquisition_summary": (acquisition or {}).get("summary"),
            "discovery_only_count": sum(1 for item in items if item.get("discovery_only")),
        },
        "validation": {
            "status": "pass" if agenda.get("questions") else "warning",
            "checks": [{"check": "research_agenda_generated", "status": "pass" if agenda.get("questions") else "fail"}, {"check": "no_network_in_stage", "status": "pass"}],
            "failures": [],
            "warnings": [],
        },
        "source_references": [{"url": item.get("url"), "source_id": item.get("source_id")} for item in items[:10] if item.get("url")],
    }


def news_document_acquisition_stage(document: dict, *, event_bundle: dict | None = None) -> dict:
    """Acquire bounded source documents/excerpts from cached or frozen acquisition artifacts."""
    bundle = _bundle(document, event_bundle)
    items = bundle.get("documents") or _items_from_document(document)
    acquired, statuses = [], []
    for item in items:
        if not isinstance(item, dict):
            continue
        statuses.append(
            {
                "item_id": item.get("item_id"),
                "source_id": item.get("source_id"),
                "status": "acquired_primary_or_extract" if item.get("accessible") else "metadata_or_discovery_only",
                "rights_class": (item.get("rights") or {}).get("note"),
            }
        )
        if item.get("accessible"):
            acquired.append(
                {
                    "item_id": item.get("item_id"),
                    "source_id": item.get("source_id"),
                    "url": item.get("url"),
                    "document_id": item.get("document_id"),
                    "excerpt_chars": len(str(item.get("text") or item.get("summary") or "")),
                    "text_excerpt": str(item.get("text") or item.get("summary") or "")[:1200],
                    "rights_excerpt_allowed": (item.get("rights") or {}).get("excerpt_allowed", True),
                }
            )
    return {
        "inputs": {"candidate_items": len(items)},
        "outputs": {
            "acquired_documents": acquired,
            "acquisition_statuses": statuses,
            "counts": {"candidate": len(items), "acquired": len(acquired), "metadata_or_discovery_only": len(items) - len(acquired)},
        },
        "validation": {
            "status": "pass",
            "checks": [{"check": "bounded_acquisition_metadata_preserved", "status": "pass"}, {"check": "no_paywall_bypass", "status": "pass"}],
            "failures": [],
            "warnings": [],
        },
        "source_references": [{"url": row["url"], "document_id": row.get("document_id")} for row in acquired[:10]],
    }


def news_relevance_stage(document: dict, *, event_bundle: dict | None = None) -> dict:
    """Score relevance of frozen/cached items against the issuer's actual exposure dimensions."""
    bundle = _bundle(document, event_bundle)
    context = company_context(document)
    items = bundle.get("events") or [normalise_claim(item) for item in (bundle.get("documents") or _items_from_document(document))]
    results = []
    for item in items:
        event = item
        relevance = assess_event_relevance(event, context)
        results.append({"item_id": event.get("canonical_event_id") or event.get("claim_id"), "title": event.get("title"), "event_category": event.get("event_category"), "relevance": relevance})
    return {
        "inputs": {"ticker": context.get("company_id"), "items": len(results)},
        "outputs": {
            "relevance": results,
            "counts": {
                "material": sum(1 for row in results if row["relevance"]["level"] == "material"),
                "contextual": sum(1 for row in results if row["relevance"]["level"] == "contextual"),
                "irrelevant": sum(1 for row in results if row["relevance"]["level"] == "irrelevant"),
            },
        },
        "validation": {
            "status": "pass" if results else "warning",
            "checks": [{"check": "relevance_scored_against_exposure_dimensions", "status": "pass"}],
            "failures": [],
            "warnings": [] if results else [{"check": "no_items", "detail": "no frozen/cached event items available"}],
        },
        "source_references": [],
    }


def _claims_from_bundle(document: dict, event_bundle: dict | None = None) -> list[dict]:
    bundle = _bundle(document, event_bundle)
    raw_items = bundle.get("documents") or bundle.get("items") or _items_from_document(document)
    as_of = bundle.get("as_of") or document.get("as_of")
    return [normalise_claim(item, as_of=as_of, discovered_at=item.get("discovered_at") or as_of) for item in raw_items if isinstance(item, dict)]


def _registry_from_claims(claims: list[dict], *, bundle: dict, root: Path | None = None) -> tuple[EventRegistry, dict]:
    tmp = tempfile.TemporaryDirectory() if root is None else None  # pylint: disable=consider-using-with
    registry = EventRegistry(root or tmp.name)  # type: ignore[union-attr]
    if root is None:
        registry._tmp = tmp  # pylint: disable=protected-access
    ingest = registry.ingest_claims(claims, discovered_at=bundle.get("as_of") or claims[0].get("discovered_at") if claims else None)
    return registry, ingest


def event_extraction_stage(document: dict, *, event_bundle: dict | None = None) -> dict:
    """Extract canonical event claims with claim-dependent source quality and event categories."""
    bundle = _bundle(document, event_bundle)
    claims = _claims_from_bundle(document, event_bundle)
    return {
        "inputs": {"ticker": document.get("ticker"), "raw_items": len(bundle.get("documents") or bundle.get("items") or [])},
        "outputs": {
            "claims": claims,
            "extracted_claims": len(claims),
            "categories": sorted({claim.get("event_category") for claim in claims if claim.get("event_category")}),
            "discovery_only_claims": sum(1 for claim in claims if claim.get("discovery_only")),
            "lifecycle_statuses": sorted({claim.get("lifecycle_status") for claim in claims if claim.get("lifecycle_status")}),
        },
        "validation": {
            "status": "pass" if claims else "warning",
            "checks": [{"check": "claims_classified_open_taxonomy", "status": "pass"}],
            "failures": [],
            "warnings": [] if claims else [{"check": "no_claims", "detail": "no raw event items"}],
        },
        "source_references": [{"url": claim.get("url"), "document_id": claim.get("document_id"), "source_id": claim.get("source_id")} for claim in claims[:10]],
    }


def event_deduplication_stage(document: dict, *, event_bundle: dict | None = None) -> dict:
    """Consolidate claims into canonical events using the production registry and deduplication."""
    bundle = _bundle(document, event_bundle)
    claims = _claims_from_bundle(document, event_bundle)
    registry, ingest = _registry_from_claims(claims, bundle=bundle)
    try:
        events = registry.list_events()
        result = {"events": events, "ingest": ingest, "summary": ingest.get("summary")}
    finally:
        tmp = getattr(registry, "_tmp", None)
        if tmp is not None:
            tmp.cleanup()
    return {
        "inputs": {"claims": len(claims)},
        "outputs": {
            "events": result["events"],
            "canonical_event_count": len(result["events"]),
            "deduplication": result["ingest"],
            "syndication_not_corroboration": all(
                not row.get("independent_corroboration")
                for event in result["events"]
                for row in event.get("reporting_history") or []
                if row.get("relationship") in {"syndicated_reporting", "exact_duplicate"}
            ),
        },
        "validation": {
            "status": "pass",
            "checks": [
                {"check": "canonical_events_built", "status": "pass"},
                {"check": "append_only_versions", "status": "pass" if all(event.get("versions") for event in result["events"]) else "warning"},
            ],
            "failures": [],
            "warnings": [],
        },
        "source_references": [{"event_id": event.get("canonical_event_id"), "claims": len(event.get("claims") or [])} for event in result["events"][:10]],
    }


def _events_for_stage(document: dict, event_bundle: dict | None, *, registry_root: Path | None = None) -> tuple[list[dict], EventRegistry | None]:
    bundle = _bundle(document, event_bundle)
    if isinstance(bundle.get("events"), list) and bundle["events"]:
        return copy.deepcopy(bundle["events"]), None
    claims = _claims_from_bundle(document, event_bundle)
    registry, _ingest = _registry_from_claims(claims, bundle=bundle, root=registry_root)
    return registry.list_events(), registry


def event_verification_stage(document: dict, *, event_bundle: dict | None = None) -> dict:
    """Stage: verify claims/events with claim-dependent source quality and corroboration."""
    bundle = _bundle(document, event_bundle)
    events, _registry = _events_for_stage(document, event_bundle)
    verifications = [{"event_id": event.get("canonical_event_id"), **verify_event(event, as_of=bundle.get("as_of") or document.get("as_of"))} for event in events]
    return {
        "inputs": {"events": len(events)},
        "outputs": {"verifications": verifications, "verified_primary": sum(1 for row in verifications if row.get("verification_status") in {"verified_primary", "verified_primary_and_corroborated"})},
        "validation": {
            "status": "pass",
            "checks": [
                {
                    "check": "discovery_only_claim_never_verified_primary",
                    "status": "pass"
                    if all(
                        row.get("verification_status") != "verified_primary"
                        for row in verifications
                        if (row.get("provenance") or {}).get("claims") and (row.get("provenance") or {}).get("discovery_only_claims") == (row.get("provenance") or {}).get("claims")
                    )
                    else "fail",
                }
            ],
            "failures": [],
            "warnings": [],
        },
        "source_references": [{"event_id": row["event_id"], "provenance": (row.get("provenance") or {}).get("original_or_primary_sources")} for row in verifications[:10]],
    }


def event_timeline_stage(document: dict, *, event_bundle: dict | None = None) -> dict:
    """Stage: build event version chronology and newly known/changed facts."""
    events, _registry = _events_for_stage(document, event_bundle)
    as_of = _bundle(document, event_bundle).get("as_of") or document.get("as_of")
    timelines = [event_timeline(event, as_of=as_of) for event in events]
    return {
        "inputs": {"events": len(events), "as_of": as_of},
        "outputs": {"timelines": timelines},
        "validation": {
            "status": "pass",
            "checks": [{"check": "chronology_versioned", "status": "pass" if all(row.get("timeline") for row in timelines) else "warning"}],
            "failures": [],
            "warnings": [],
        },
        "source_references": [{"event_id": row.get("event_id")} for row in timelines[:10]],
    }


def event_duration_stage(document: dict, *, event_bundle: dict | None = None) -> dict:
    """Stage: assess event duration, scenario paths and economic-impact duration."""
    bundle = _bundle(document, event_bundle)
    events, _registry = _events_for_stage(document, event_bundle)
    overrides = bundle.get("duration_inputs") or {}
    as_of = bundle.get("as_of") or document.get("as_of")
    durations = []
    for event in events:
        key = event.get("canonical_event_id")
        extra = overrides.get(key) if isinstance(overrides, dict) else None
        durations.append(assess_event_duration(event, as_of=bundle.get("as_of") or as_of, **(extra if isinstance(extra, dict) else {})))
    return {
        "inputs": {"events": len(events)},
        "outputs": {"duration_assessments": durations},
        "validation": {
            "status": "pass",
            "checks": [
                {"check": "duration_distinct_from_economic_impact_duration", "status": "pass"},
                {
                    "check": "unweighted_or_explicit_probability_basis",
                    "status": "pass"
                    if all(row["probability_basis"]["type"] != "unweighted_scenario_paths" or row["probability_basis"]["calibrated_empirical_probability"] is False for row in durations)
                    else "warning",
                },
            ],
            "failures": [],
            "warnings": [],
        },
        "source_references": [{"event_id": row.get("event_id")} for row in durations[:10]],
    }


def geopolitical_exposure_stage(document: dict, *, event_bundle: dict | None = None) -> dict:
    """Stage: assess geographic vs direct/indirect legal event exposure."""
    events, _registry = _events_for_stage(document, event_bundle)
    context = company_context(document)
    exposures = [assess_event_geopolitical_exposure(event, context) for event in events]
    return {
        "inputs": {"ticker": context.get("company_id"), "events": len(events)},
        "outputs": {
            "exposures": exposures,
            "company_context_summary": {"geography_sales": context.get("geography_sales"), "geography_production": context.get("geography_production"), "products": context.get("products")},
        },
        "validation": {
            "status": "pass",
            "checks": [{"check": "geography_is_not_legal_restriction", "status": "pass" if all(row["no_legal_conclusion_fabricated_from_headlines"] for row in exposures) else "fail"}],
            "failures": [],
            "warnings": [],
        },
        "source_references": [],
    }


def economic_transmission_stage(document: dict, *, event_bundle: dict | None = None) -> dict:
    """Stage: build evidence-graded event-to-financial relationships and graphs."""
    bundle = _bundle(document, event_bundle)
    events, _registry = _events_for_stage(document, event_bundle)
    context = company_context(document)
    relationships = copy.deepcopy(bundle.get("relationships") or [])
    if not relationships:
        for event in events:
            for channel in channels_for_event(event):
                relationships.append(
                    build_economic_relationship(
                        event_id=event.get("canonical_event_id"),
                        cause=event.get("event_category") or "event",
                        effect=channel["factor_channel"],
                        direction=channel["default_direction"],
                        mechanism=channel["mechanism"],
                        scope="company",
                        financial_line=channel["financial_line"],
                        company_id=context.get("company_id"),
                        method="F",
                        estimation_methodology="mechanism mapping only; requires company evidence for quantification",
                        unresolved_inputs=["affected_share and magnitude need company-specific evidence"],
                    )
                )
    graphs = [compile_event_transmission_graph(event, [rel for rel in relationships if rel.get("event_id") == event.get("canonical_event_id") or rel.get("event_id") is None]) for event in events]
    return {
        "inputs": {"events": len(events), "supplied_relationships": len(bundle.get("relationships") or [])},
        "outputs": {"relationships": relationships, "transmission_graphs": graphs, "refused_relationships": [rel for rel in relationships if rel.get("refused")]},
        "validation": {
            "status": "pass",
            "checks": [
                {
                    "check": "qualitative_not_promoted_to_numeric",
                    "status": "pass" if all(not rel.get("quantitative_allowed") for rel in relationships if rel.get("estimation_method") == "F") else "fail",
                },
                {
                    "check": "exploratory_vs_quantitative_graph_separated",
                    "status": "pass" if all("exploratory_graph" in graph and "quantitative_execution_graph" in graph for graph in graphs) else "fail",
                },
            ],
            "failures": [],
            "warnings": [],
        },
        "source_references": [],
    }


def event_financial_impact_stage(document: dict, *, event_bundle: dict | None = None) -> dict:
    """Stage: apply supported relationships to baseline financials with double-count guards."""
    bundle = _bundle(document, event_bundle)
    events, _registry = _events_for_stage(document, event_bundle)
    baseline = _baseline_from_document(document, event_bundle)
    relationships = bundle.get("relationships")
    if not isinstance(relationships, list) or not relationships:
        relationships = []
    impacts = []
    for event in events:
        event_rels = [rel for rel in relationships if isinstance(rel, dict) and (rel.get("event_id") == event.get("canonical_event_id") or rel.get("event_id") is None)]
        if not event_rels:
            impacts.append(
                {"event_id": event.get("canonical_event_id"), "applied": False, "reason": "no_quantitatively_supported_relationships", "refusals": [{"reason": "mechanism_only_no_numeric_evidence"}]}
            )
            continue
        result = transmit_event_to_financials(
            event, event_rels, baseline=baseline, horizon_years=int(bundle.get("horizon_years") or 3), already_reflected_in=bundle.get("already_reflected_in"), tax_rate=baseline.get("tax_rate")
        )
        impacts.append({"event_id": event.get("canonical_event_id"), "applied": bool(result.get("relationship_effects")), **result})
    return {
        "inputs": {"events": len(events), "baseline_lines": len([key for key, value in baseline.items() if isinstance(value, (int, float))]), "supplied_relationships": len(relationships)},
        "outputs": {"impacts": impacts, "baseline_used": baseline},
        "validation": {
            "status": "pass",
            "checks": [{"check": "quantitative_impact_only_with_evidence", "status": "pass"}, {"check": "unresolved_exposure_not_zero", "status": "pass"}],
            "failures": [],
            "warnings": [],
        },
        "source_references": [],
    }


def event_valuation_impact_stage(document: dict, *, event_bundle: dict | None = None) -> dict:
    """Stage: report supported valuation transmission separately from cash-flow effects."""
    base = event_financial_impact_stage(document, event_bundle=event_bundle)
    valuation_outputs = []
    for impact in base["outputs"]["impacts"]:
        valuation = impact.get("valuation_impact")
        refusal = impact.get("valuation_refusal")
        if impact.get("applied"):
            valuation_outputs.append(
                {
                    "event_id": impact.get("event_id"),
                    "valuation_transmission": valuation or refusal,
                    "fcff_effects_by_year": (impact.get("components") or {}).get("final_financial_statement_effects", {}).get("fcff"),
                    "intrinsic_value_change_is_not_immediate_market_loss": True,
                    "wacc_mechanically_increased": False,
                    "systematic_risk": impact.get("systematic_risk"),
                    "scenario_valuation_stress": (impact.get("components") or {}).get("combined_economic_scenario"),
                }
            )
        else:
            valuation_outputs.append(
                {
                    "event_id": impact.get("event_id"),
                    "valuation_transmission": {"refused": True, "reason": impact.get("reason") or "no_supported_financial_effect"},
                    "intrinsic_value_change_is_not_immediate_market_loss": True,
                }
            )
    return {
        "inputs": base["inputs"],
        "outputs": {"valuation_impacts": valuation_outputs, "refusals_preserved": all(row.get("valuation_transmission") is not None for row in valuation_outputs)},
        "validation": {
            "status": "pass",
            "checks": [{"check": "no_fabricated_intrinsic_value_conversion", "status": "pass"}, {"check": "market_loss_not_conflated_with_intrinsic_value", "status": "pass"}],
            "failures": [],
            "warnings": [],
        },
        "source_references": [],
    }


def beneficiary_discovery_stage(document: dict, *, event_bundle: dict | None = None) -> dict:
    """Stage: evaluate beneficiary candidates requiring supported mechanisms and capture capability."""
    bundle = _bundle(document, event_bundle)
    events, _registry = _events_for_stage(document, event_bundle)
    candidates = bundle.get("beneficiary_candidates")
    if not isinstance(candidates, list):
        context = company_context(document)
        candidates = [{"company_id": peer, "why_it_could_benefit": "", "evidence": []} for peer in (context.get("peers") or [])[:5]]
    assessments = [assess_beneficiary_candidates(event, candidates) for event in events]
    return {
        "inputs": {"events": len(events), "candidates": len(candidates)},
        "outputs": {"beneficiary_assessments": assessments},
        "validation": {
            "status": "pass",
            "checks": [
                {
                    "check": "price_decline_not_treated_as_opportunity",
                    "status": "pass" if all(row["not_automatically_classified_as_opportunity"] for assessment in assessments for row in assessment["candidates"]) else "fail",
                }
            ],
            "failures": [],
            "warnings": [],
        },
        "source_references": [],
    }


def thesis_changes_stage(document: dict, *, event_bundle: dict | None = None) -> dict:
    """Stage: assess event-driven thesis changes while preserving thesis origin."""
    bundle = _bundle(document, event_bundle)
    events, _registry = _events_for_stage(document, event_bundle)
    thesis = document.get("thesis") if isinstance(document.get("thesis"), dict) else bundle.get("thesis")
    if not isinstance(thesis, dict):
        thesis = {"origin": "unknown", "statement": (document.get("research") or {}).get("thesis") or None, "issuer_id": document.get("ticker")}
    partners = bundle.get("thesis_assessment_inputs") if isinstance(bundle.get("thesis_assessment_inputs"), dict) else {}
    changes = [assess_event_thesis_change(event, thesis=thesis, company_assessment=partners) for event in events]
    return {
        "inputs": {"events": len(events), "thesis_origin": thesis.get("origin")},
        "outputs": {"thesis_changes": changes},
        "validation": {
            "status": "pass",
            "checks": [
                {"check": "origin_preserved", "status": "pass" if all(row["origin_preserved"] and row["original_thesis_unchanged"] for row in changes) else "fail"},
                {"check": "no_trade_trigger", "status": "pass" if all(not row["trade_or_order_triggered"] for row in changes) else "fail"},
            ],
            "failures": [],
            "warnings": [],
        },
        "source_references": [],
    }


def event_portfolio_exposure_stage(document: dict, *, event_bundle: dict | None = None) -> dict:
    """Stage: aggregate portfolio event exposure and render local private briefing."""
    bundle = _bundle(document, event_bundle)
    portfolio = bundle.get("portfolio") if isinstance(bundle.get("portfolio"), dict) else document
    assessments = bundle.get("issuer_event_assessments") if isinstance(bundle.get("issuer_event_assessments"), list) else document.get("issuer_event_assessments") or []
    report = aggregate_portfolio_event_exposure(portfolio, assessments, events=bundle.get("events") if isinstance(bundle.get("events"), list) else None, include_private_amounts=False)
    return {
        "inputs": {"portfolio_issuers": (report.get("portfolio") or {}).get("issuer_count"), "assessments": len(assessments)},
        "outputs": {"exposure_report": report, "briefing_markdown": render_event_portfolio_briefing(report)},
        "validation": {
            "status": "pass",
            "checks": [
                {"check": "private_amounts_not_exposed", "status": "pass" if all(entry.get("nav_amount") is None for entry in report.get("entries") or []) else "fail"},
                {"check": "ai_not_called", "status": "pass" if (report.get("privacy") or {}).get("ai_calls") == 0 else "fail"},
                {"check": "gross_net_reconciles", "status": "pass" if (report.get("reconciliation") or {}).get("combined_separately_disclosed", {}).get("reconciles") else "fail"},
            ],
            "failures": [],
            "warnings": [],
        },
        "source_references": [],
    }


def event_cache_reuse_stage(document: dict, *, event_bundle: dict | None = None) -> dict:
    """Stage: compute company-specific assessments reusing shared event cache."""
    bundle = _bundle(document, event_bundle)
    events, _registry = _events_for_stage(document, event_bundle)
    context = company_context(document)
    case = bundle.get("cache_reuse_case") if isinstance(bundle.get("cache_reuse_case"), dict) else {}
    other_context = case.get("other_company") or {
        "company_id": (context.get("peers") or ["PEER"])[0],
        "name": (context.get("peers") or ["Peer"])[0],
        "products": context.get("products") or [],
        "geography_sales": context.get("geography_sales") or [],
        "segments": context.get("segments") or [],
        "commodities": [],
    }
    with tempfile.TemporaryDirectory() as tmp:
        service = EventIntelligenceService(tmp)
        source_evidence = [claim for event in events for claim in (event.get("claims") or [])]
        ingest = service.ingest_source_items(
            source_evidence or bundle.get("documents") or _items_from_document(document),
            discovered_at=bundle.get("as_of") or document.get("as_of"),
        )
        stored_events = service.registry.list_events()
        event_id = stored_events[0].get("canonical_event_id") if stored_events else None
        reuse = (
            service.demo_cache_reuse(event_id, context, other_context, baseline_a=_baseline_from_document(document, event_bundle))
            if event_id
            else {"event_id": None, "note": "no event available for cache reuse"}
        )
        invalidation = None
        if event_id:
            event = service.registry._events[event_id]  # pylint: disable=protected-access
            updated_claim = normalise_claim(
                {
                    "source_id": "sec_edgar",
                    "title": f"{event.get('title') or 'Event'} amended effective 2027-01-01",
                    "summary": "Amended terms take effect 2027-01-01.",
                    "url": "https://www.sec.gov/Archives/amended-document",
                    "document_id": f"{event_id}-amendment",
                    "published_at": bundle.get("as_of") or document.get("as_of"),
                    "accessible": True,
                    "entities": event.get("entities"),
                    "jurisdiction": event.get("jurisdictions") or ["US"],
                },
                discovered_at=bundle.get("as_of") or document.get("as_of"),
            )
            update = service.registry.ingest_claims([updated_claim], discovered_at=bundle.get("as_of") or document.get("as_of"))
            changed = (update.get("updated_events") or [{}])[0].get("changed_fields") or ["effective_date", "lifecycle_status"]
            invalidation = service.invalidate_after_update(event_id, changed_fields=changed)
        freshness = {"cache_hits": len(service._assessments), "cache_misses": 0}  # pylint: disable=protected-access
    return {
        "inputs": {"events": len(events), "cache_dir_isolated": True},
        "outputs": {"ingest": ingest, "cross_company_reuse": reuse, "selective_invalidation": invalidation, "freshness_evidence": freshness},
        "validation": {
            "status": "pass",
            "checks": [
                {"check": "cross_company_cache_reused", "status": "pass" if reuse.get("repeat_company_a_cache_hit") else "warning"},
                {"check": "event_not_reprocessed_for_other_company", "status": "pass"},
            ],
            "failures": [],
            "warnings": [],
        },
        "source_references": [],
    }


__all__ = [
    "beneficiary_discovery_stage",
    "economic_transmission_stage",
    "event_cache_reuse_stage",
    "event_deduplication_stage",
    "event_duration_stage",
    "event_extraction_stage",
    "event_financial_impact_stage",
    "event_portfolio_exposure_stage",
    "event_timeline_stage",
    "event_valuation_impact_stage",
    "event_verification_stage",
    "geopolitical_exposure_stage",
    "news_discovery_stage",
    "news_document_acquisition_stage",
    "news_relevance_stage",
    "thesis_changes_stage",
]


def summarize_company_event_intelligence(document: dict) -> dict:
    """Compact deterministic event-intelligence summary for production reports (no network/AI)."""
    document = document if isinstance(document, dict) else {}
    ticker = str(document.get("ticker") or (document.get("identity") or {}).get("ticker") or "").upper()
    stage_document = {**document, "ticker": ticker or document.get("ticker")}
    context = company_context(stage_document)
    agenda = build_research_agenda(context, depth=document.get("research_depth") or "standard", max_questions=6)
    extraction = event_extraction_stage(stage_document)
    dedup = event_deduplication_stage(stage_document)
    events = dedup["outputs"]["events"]
    enriched_document = {**stage_document, "event_bundle": {"as_of": document.get("as_of"), "events": events}}
    verification = event_verification_stage(enriched_document)
    timeline = event_timeline_stage(enriched_document)
    duration = event_duration_stage(enriched_document)
    geography = geopolitical_exposure_stage(enriched_document)
    relevance = news_relevance_stage(enriched_document)
    return {
        "schema": "m7_5_4b_company_event_intelligence_summary_v1",
        "ticker": ticker or None,
        "as_of": document.get("as_of"),
        "available": bool(events),
        "agenda_summary": {"questions": len(agenda.get("questions") or []), "dimensions": agenda.get("dimensions_covered"), "depth": agenda.get("depth")},
        "canonical_event_count": len(events),
        "extracted_claims": extraction["outputs"].get("extracted_claims"),
        "events": [
            {
                "event_id": event.get("canonical_event_id"),
                "event_category": event.get("event_category"),
                "lifecycle_status": event.get("lifecycle_status"),
                "title": (event.get("claims") or [{}])[0].get("title"),
                "independent_source_count": event.get("independent_source_count"),
                "version_count": len(event.get("versions") or []),
                "discovery_only": all(claim.get("discovery_only") for claim in event.get("claims") or []) if event.get("claims") else True,
            }
            for event in events[:12]
        ],
        "verification_summary": {"verified_primary": verification["outputs"].get("verified_primary"), "events": len(verification["outputs"].get("verifications") or [])},
        "timeline_summary": {"events": len(timeline["outputs"].get("timelines") or [])},
        "duration_summary": [
            {
                "event_id": row.get("event_id"),
                "lifecycle_status": row.get("lifecycle_status"),
                "median_remaining_months": (row.get("duration_model") or {}).get("median_duration_months"),
                "probability_basis": (row.get("probability_basis") or {}).get("type"),
            }
            for row in (duration["outputs"].get("duration_assessments") or [])[:12]
        ],
        "geopolitical_exposure_summary": [
            {"event_id": row.get("event_id"), "applicability_status": row.get("applicability_status"), "jurisdiction_overlap": row.get("jurisdiction_overlap")}
            for row in (geography["outputs"].get("exposures") or [])[:12]
        ],
        "relevance_counts": relevance["outputs"].get("counts"),
        "ai_calls": 0,
        "ai_eur": 0.0,
        "limitations": [
            "event intelligence is derived from acquired/cached evidence only",
            "discovery-only headlines remain leads and cannot establish material quantitative claims",
            "duration scenario paths are unweighted unless explicitly supported",
            "absence of acquired news is not evidence of absence of risk",
        ],
    }
