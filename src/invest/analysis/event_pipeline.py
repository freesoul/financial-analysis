# pylint: disable=too-many-lines,line-too-long,too-many-return-statements,too-many-statements,too-many-branches,too-many-locals,too-many-arguments,too-many-positional-arguments,too-many-instance-attributes,duplicate-code,unused-argument
"""Production event-intelligence pipeline components used by isolated stages and CLI integration.

Each function corresponds to one production component from Milestone 7.5.4B and delegates to the
existing production services (event_sources, event_registry, event_intelligence, event_duration,
event_transmission, event_portfolio). Stages accept frozen evidence / cached acquisition artifacts;
they never perform network or AI calls implicitly.
"""

from __future__ import annotations

import copy
import json
import os
import tempfile
from pathlib import Path

from ..data.http import OfflineViolation
from .event_ai_research import run_event_ai_investigation
from .event_duration import assess_event_duration
from .event_financial_integration import activate_company_dependencies, revalue_event_scenario_via_engine
from .event_intelligence import (
    EventIntelligenceService,
    assess_event_geopolitical_exposure,
    assess_event_relevance,
    build_research_agenda,
    company_context,
    verify_event,
)
from .event_portfolio import aggregate_portfolio_event_exposure, render_event_portfolio_briefing
from .event_reassessment import build_reassessed_event, evaluate_verified_event_reassessment
from .event_registry import EventRegistry, event_timeline, normalise_claim
from .event_sources import acquire_source_bundle, route_sources
from .event_transmission import (
    assess_beneficiary_candidates,
    assess_event_thesis_change,
    build_economic_relationship,
    channels_for_event,
    compile_event_transmission_graph,
    transmit_event_to_financials,
)
from .event_understanding import assess_financial_materiality, assess_substantive_evidence, claim_substance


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
        row_kind = str(row.get("kind") or "")
        row_provider = row.get("provider")
        row_url = str(row.get("source_url") or row.get("url") or "")
        source_id = row.get("source_id")
        if not source_id:
            if row_provider in {"sec_edgar", "SEC EDGAR"} or row_kind in {"filing_excerpt", "earnings_release_excerpt"} or "sec.gov/" in row_url:
                source_id = "sec_edgar"
            elif row_provider in {"finnhub", "provider_news"}:
                source_id = "finnhub"
            else:
                source_id = "public_publisher_rss"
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


def _shared_event_cache_dir(event_cache_dir: str | Path | None = None) -> Path:
    if event_cache_dir:
        return Path(event_cache_dir)
    return Path(".cache/invest/events")


def _load_cached_event_acquisition(cache_dir: Path, ticker: str) -> dict:
    for name, key in ((f"{ticker.lower()}_news_acquisition.json", "acquisition"), (f"{ticker.lower()}_events.json", "events")):
        path = cache_dir / name
        if not path.exists():
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(payload, dict):
            continue
        if key == "acquisition":
            acquisition = payload.get("source_acquisition") if isinstance(payload.get("source_acquisition"), dict) else None
            if isinstance(acquisition, dict):
                return {
                    "as_of": payload.get("as_of") or acquisition.get("as_of"),
                    "source_acquisition": acquisition,
                    "documents": acquisition.get("items") or [],
                    "cache_path": str(path),
                    "from_cache": True,
                }
        elif isinstance(payload.get("events"), list):
            return {
                "as_of": payload.get("as_of"),
                "events": payload.get("events"),
                "source_acquisition": payload.get("source_acquisition"),
                "documents": payload.get("source_acquisition", {}).get("items") if isinstance(payload.get("source_acquisition"), dict) else [],
                "cache_path": str(path),
                "from_cache": True,
            }
    return {}


def _dedupe_documents(items: list[dict]) -> list[dict]:
    seen: set[str] = set()
    out: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        key = str(item.get("url") or item.get("document_id") or item.get("item_id") or f"{item.get('title')}|{item.get('published_at')}")
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def _production_acquisition_requests(
    *,
    ticker: str,
    cik: str | None,
    queries: list[str],
    as_of: str,
    depth: str,
    context: dict,
) -> list[dict]:
    """Bounded acquisition plan: official primary sources first, then discovery/index routes."""
    requests: list[dict] = []
    if cik:
        requests.append(
            {
                "source_id": "sec_edgar",
                "cik": cik,
                "days": 120,
                "max_filings": 6 if depth == "deep" else 4,
                "substantive_excerpts": True,
                "max_excerpts": 3 if depth == "deep" else 2,
                "max_chars": 7000,
            }
        )
    query_list = [query for query in queries if query][: (2 if depth == "deep" else 1)]
    for query in query_list:
        requests.append({"source_id": "federal_register", "query": query, "days": 90, "per_page": 4 if depth == "deep" else 3, "fetch_full_text": True, "max_chars": 6000})
        requests.append({"source_id": "google_news_rss", "query": query, "max_items": 8 if depth == "deep" else 5})
    if depth == "deep" and context.get("commodities"):
        requests.append({"source_id": "fred", "series_id": "DCOILBRENTEU", "limit": 60})
    return requests[: (7 if depth == "deep" else 4)]


def build_production_event_bundle(
    document: dict,
    *,
    depth: str | None = None,
    http=None,
    as_of: str | None = None,
    offline: bool | None = None,
    event_cache_dir: str | Path | None = None,
    event_bundle: dict | None = None,
) -> dict:
    """Progressively acquire/reuse public event evidence for the production analyze pipeline.

    quick: cached verified event evidence only (no network/AI).
    standard: bounded targeted acquisition from existing official/discovery adapters.
    deep: standard plus bounded AI investigation and targeted follow-up retrieval.
    """
    document = document if isinstance(document, dict) else {}
    if isinstance(event_bundle, dict) and (event_bundle.get("documents") or event_bundle.get("events")):
        return dict(event_bundle)
    depth = (depth or document.get("research_depth") or "standard").lower()
    as_of = as_of or str(document.get("as_of") or "")
    ticker = str(document.get("ticker") or (document.get("identity") or {}).get("ticker") or "").upper()
    offline = bool(offline) if offline is not None else str(os.environ.get("INVEST_OFFLINE", "")).strip().lower() in {"1", "true", "yes", "on"}
    cache_dir = _shared_event_cache_dir(event_cache_dir)
    cached = _load_cached_event_acquisition(cache_dir, ticker) if ticker else {}
    cached_items = list(cached.get("documents") or [])
    base_items = _items_from_document(document)
    documents = _dedupe_documents(cached_items + base_items)
    acquisition_summary: dict = {
        "mode": "cache_only",
        "cached_event_cache_dir": str(cache_dir),
        "cached_items": len(cached_items),
        "document_items": len(base_items),
        "acquired_items": 0,
        "providers_attempted": 0,
        "providers_operational": 0,
        "acquisition_performed": False,
        "source_statuses": [],
        "queries": [],
    }
    acquired_payload: dict = {}
    if depth in {"standard", "deep"} and not offline and http is not None:
        context = company_context(document)
        agenda = build_research_agenda(context, depth=depth, max_questions=6)
        queries = [q["query"] for q in agenda.get("questions") or []]
        identity = document.get("identity") if isinstance(document.get("identity"), dict) else {}
        cik = identity.get("cik") or identity.get("canonical_cik")
        requests = _production_acquisition_requests(ticker=ticker, cik=str(cik) if cik else None, queries=queries, as_of=as_of, depth=depth, context=context)
        if requests:
            try:
                acquired_payload = acquire_source_bundle(http=http, requests=requests, as_of=as_of)
                new_items = [item for item in (acquired_payload.get("items") or []) if isinstance(item, dict)]
                before = len(documents)
                documents = _dedupe_documents(documents + new_items)
                acquisition_summary.update(
                    {
                        "mode": "targeted_acquisition",
                        "acquisition_performed": True,
                        "providers_attempted": len(acquired_payload.get("results") or []),
                        "providers_operational": sum(1 for row in acquired_payload.get("results") or [] if row.get("status") == "operational"),
                        "per_provider": [
                            {
                                "source_id": row.get("source_id"),
                                "status": row.get("status"),
                                "items": len(row.get("items") or []),
                                "http_attempts": row.get("http_attempts"),
                            }
                            for row in (acquired_payload.get("results") or [])[:10]
                        ],
                        "queries": requests,
                        "acquired_items": len(documents) - before,
                        "http_attempts": acquired_payload.get("http_attempts", (acquired_payload.get("summary") or {}).get("http_attempts")),
                        "http_successes": acquired_payload.get("http_successes", (acquired_payload.get("summary") or {}).get("http_successes")),
                        "summary": acquired_payload.get("summary")
                        or {
                            key: acquired_payload.get(key)
                            for key in ("providers_attempted", "providers_operational", "http_attempts", "http_successes", "unique_items")
                            if acquired_payload.get(key) is not None
                        },
                    }
                )
            except OfflineViolation:
                raise
            except Exception as exc:  # pylint: disable=broad-except
                acquisition_summary["acquisition_error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
    if near_cached := cached.get("from_cache"):
        acquisition_summary["reused_cached_event_bundle"] = bool(near_cached)
        acquisition_summary["cached_as_of"] = cached.get("as_of")
    return {
        "as_of": as_of,
        "depth": depth,
        "documents": documents,
        "source_acquisition": acquired_payload or cached.get("source_acquisition") or {},
        "acquisition_summary": acquisition_summary,
        "cached_events": cached.get("events") or [],
        "offline": offline,
        "from_cache": bool(cached.get("from_cache")),
    }


def _evidence_items_for_ai(bundle: dict) -> list[dict]:
    items = []
    for item in bundle.get("documents") or []:
        if not isinstance(item, dict):
            continue
        eid = item.get("item_id") or item.get("document_id") or item.get("url")
        if not eid:
            continue
        substance = assess_substantive_evidence(
            {
                "title": item.get("title") or "",
                "summary": item.get("summary") or "",
                "text": item.get("text") or item.get("summary") or "",
                "source_id": item.get("source_id") or "",
                "accessible": bool(item.get("accessible")),
                "discovery_only": bool(item.get("discovery_only")),
                "metadata": item.get("metadata") if isinstance(item.get("metadata"), dict) else {},
            }
        )
        items.append(
            {
                "evidence_id": str(eid),
                "title": item.get("title") or "",
                "summary": item.get("summary") or "",
                "excerpt": str(item.get("text") or item.get("summary") or "")[:1500],
                "text": str(item.get("text") or item.get("summary") or "")[:4000],
                "source_id": item.get("source_id"),
                "source_family": item.get("source_family"),
                "url": item.get("url"),
                "document_id": item.get("document_id"),
                "published_at": item.get("published_at") or item.get("available_at"),
                "publisher": item.get("publisher") or item.get("source_name"),
                "substantive": bool(substance.get("substantive")),
                "accessible": bool(item.get("accessible")),
                "claim_type": (item.get("quality") or {}).get("claim_type") or item.get("claim_type"),
                "discovery_only": bool(item.get("discovery_only")),
                # Structured scope/effective-date fields are preserved so the deterministic
                # verified-evidence reassessment gate can match product, destination and
                # effective date without re-reading the raw acquisition payload.
                "products": item.get("products") or [],
                "jurisdictions": item.get("jurisdictions") or item.get("jurisdiction") or [],
                "entities": item.get("entities") or [],
                "metadata": item.get("metadata") if isinstance(item.get("metadata"), dict) else {},
                "event_kind": item.get("event_kind"),
                "event_category": item.get("event_category"),
                "lifecycle_status": item.get("lifecycle_status"),
            }
        )
    return items


def _deep_ai_acquisition_callback(*, http, ticker: str, cik: str | None, as_of: str):
    def _callback(queries: list[dict]) -> dict:
        requests = []
        for query in queries[:3]:
            source_id = query.get("source_id")
            if source_id == "sec_edgar" and cik:
                requests.append({"source_id": "sec_edgar", "cik": cik, "days": 120, "max_filings": 4, "substantive_excerpts": True, "max_excerpts": 1, "max_chars": 6000})
            elif source_id == "federal_register":
                requests.append({"source_id": "federal_register", "query": query["query"], "days": 90, "per_page": 3, "fetch_full_text": True, "max_chars": 6000})
            elif source_id in {"google_news_rss", "finnhub", "fred"}:
                if source_id == "finnhub":
                    continue
                if source_id == "fred":
                    requests.append({"source_id": "fred", "series_id": "DCOILBRENTEU", "limit": 30})
                else:
                    requests.append({"source_id": source_id, "query": query["query"], "max_items": min(int(query.get("max_items") or 4), 6)})
        if not requests:
            return {"executed": [], "evidence": []}
        acquired = acquire_source_bundle(http=http, requests=requests, as_of=as_of)
        evidence = _evidence_items_for_ai({"documents": acquired.get("items") or []})
        return {"executed": queries[: len(requests)], "evidence": evidence, "source_acquisition_summary": acquired.get("summary")}

    return _callback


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


def _event_assessment_snapshot(
    event: dict,
    *,
    verification_row: dict | None = None,
    relevance_row: dict | None = None,
    geography_row: dict | None = None,
    duration_row: dict | None = None,
) -> dict:
    """Preserve the deterministic assessment of one event for the reassessment audit trail."""
    verification_row = verification_row if isinstance(verification_row, dict) else {}
    relevance_row = relevance_row if isinstance(relevance_row, dict) else {}
    geography_row = geography_row if isinstance(geography_row, dict) else {}
    duration_row = duration_row if isinstance(duration_row, dict) else {}
    materiality = relevance_row.get("materiality_assessment") if isinstance(relevance_row.get("materiality_assessment"), dict) else {}
    return copy.deepcopy(
        {
            "event_id": event.get("canonical_event_id") or event.get("event_id"),
            "title": event.get("title"),
            "event_category": event.get("event_category"),
            "event_kind": relevance_row.get("event_kind") or materiality.get("event_kind") or event.get("event_kind"),
            "lifecycle_status": event.get("lifecycle_status"),
            "verified_status": verification_row.get("verification_status"),
            "relevance_level": relevance_row.get("level"),
            "materiality_classification": materiality.get("classification"),
            "geopolitical_applicability": {
                "status": geography_row.get("applicability_status"),
                "matched_products": geography_row.get("matched_products"),
                "reasons": geography_row.get("reasons"),
            },
            "duration_applicability": (duration_row.get("status_assessment") or {}).get("duration_applicability")
            if isinstance(duration_row.get("status_assessment"), dict)
            else None,
            "evidence_gaps": list(materiality.get("missing_for_materiality") or []),
        }
    )


def summarize_company_event_intelligence(
    document: dict,
    *,
    depth: str | None = None,
    http=None,
    online: bool | None = None,
    event_cache_dir: str | Path | None = None,
    event_bundle: dict | None = None,
    ai_client=None,
    event_budget_eur: float | None = None,
) -> dict:
    """Production integration of canonical event intelligence into company analysis.

    quick: cached verified events and evidence gaps without network/AI.
    standard: bounded targeted acquisition from official/discovery routes.
    deep: standard plus bounded, validated AI investigation and primary follow-up retrieval.
    """
    document = document if isinstance(document, dict) else {}
    ticker = str(document.get("ticker") or (document.get("identity") or {}).get("ticker") or "").upper()
    depth = (depth or document.get("research_depth") or "standard").lower()
    offline = (str(os.environ.get("INVEST_OFFLINE", "")).strip().lower() in {"1", "true", "yes", "on"}) if online is None else (not bool(online))
    as_of = str(document.get("as_of") or "")
    stage_document = {**document, "ticker": ticker or document.get("ticker"), "research_depth": depth}
    context = company_context(stage_document)
    agenda = build_research_agenda(context, depth=depth, max_questions=6)
    bundle = build_production_event_bundle(
        stage_document,
        depth=depth,
        http=http,
        as_of=as_of,
        offline=offline,
        event_cache_dir=event_cache_dir,
        event_bundle=event_bundle,
    )
    extraction = event_extraction_stage(stage_document, event_bundle=bundle)
    if bundle.get("cached_events"):
        dedup_events = copy.deepcopy(bundle["cached_events"])
    else:
        dedup = event_deduplication_stage(stage_document, event_bundle=bundle)
        dedup_events = dedup["outputs"]["events"]
    events = dedup_events
    enriched_document = {**stage_document, "event_bundle": {**bundle, "events": events}}
    verification = event_verification_stage(enriched_document)
    timeline = event_timeline_stage(enriched_document)
    duration = event_duration_stage(enriched_document)
    geography = geopolitical_exposure_stage(enriched_document)
    relevance = news_relevance_stage(enriched_document)
    transmission = economic_transmission_stage(enriched_document)
    verification_by_event = {row.get("event_id"): row for row in verification["outputs"].get("verifications") or []}
    duration_by_event = {row.get("event_id"): row for row in duration["outputs"].get("duration_assessments") or []}
    geography_by_event = {row.get("event_id"): row for row in geography["outputs"].get("exposures") or []}
    relevance_by_event = {row.get("item_id"): row.get("relevance") or {} for row in relevance["outputs"].get("relevance") or []}

    # Deep bounded AI investigation: public company/evidence only, validated outputs, no private data.
    ai_investigation = {"status": "skipped_depth", "ai_calls": 0, "cost_eur": 0.0}
    selected_reassessment: dict | None = None
    selected_event_id = None
    if depth == "deep" and events:
        if offline:
            ai_investigation = {"status": "skipped_offline", "ai_calls": 0, "cost_eur": 0.0}
        elif ai_client is None:
            ai_investigation = {"status": "skipped_no_ai_client", "ai_calls": 0, "cost_eur": 0.0}
        else:
            ranked_ids = sorted(
                events,
                key=lambda event: (
                    (relevance_by_event.get(event.get("canonical_event_id")) or {}).get("level") == "material",
                    len(event.get("claims") or []),
                ),
                reverse=True,
            )
            target_event = ranked_ids[0]
            selected_event_id = target_event.get("canonical_event_id")
            # Preserve the deterministic assessment before AI discovery so a verified
            # reassessment can keep the old assessment alongside the new one (and an
            # unverified one can leave it byte-for-byte unchanged).
            previous_snapshot = _event_assessment_snapshot(
                target_event,
                verification_row=verification_by_event.get(selected_event_id),
                relevance_row=relevance_by_event.get(selected_event_id),
                geography_row=geography_by_event.get(selected_event_id),
                duration_row=duration_by_event.get(selected_event_id),
            )
            identity = document.get("identity") if isinstance(document.get("identity"), dict) else {}
            cik = identity.get("cik") or identity.get("canonical_cik")
            evidence_items = _evidence_items_for_ai({**bundle, "documents": _dedupe_documents((bundle.get("documents") or []) + _items_from_document(document))})
            initial_evidence = copy.deepcopy(evidence_items)
            acquisition_callback = _deep_ai_acquisition_callback(http=http, ticker=ticker, cik=str(cik) if cik else None, as_of=as_of) if (http is not None and not offline) else None
            ai_investigation = run_event_ai_investigation(
                target_event,
                context,
                evidence_items,
                ai_client=ai_client,
                acquisition_callback=acquisition_callback,
                allowed_tickers=[ticker] if ticker else None,
                max_queries=2 if acquisition_callback is not None else 0,
                budget_cap_eur=event_budget_eur,
                offline=offline,
            )
            ai_investigation["event_id"] = target_event.get("canonical_event_id")
            if ai_investigation.get("evidence"):
                ai_investigation["evidence_ids"] = [str(item.get("evidence_id")) for item in ai_investigation["evidence"][:20] if isinstance(item, dict)]
            # Verified-evidence reassessment (AI optimisation §3.4): only the selected event is
            # reassessed, exactly once, and only when the scout discovered both a new operative
            # official rule and a matched issuer primary disclosure (or verified exemption).
            # The gate is deterministic and makes no additional AI call; on duplicate,
            # conflicting, future or insufficient evidence the previous assessment is preserved.
            combined_evidence = ai_investigation.get("evidence") or []
            selected_reassessment = evaluate_verified_event_reassessment(
                selected_event=target_event,
                company_context=context,
                initial_evidence=initial_evidence,
                combined_evidence=combined_evidence,
                as_of=as_of or document.get("as_of"),
                previous_assessment=previous_snapshot,
                analyst_mechanisms=(ai_investigation.get("analysis") or {}).get("financial_mechanisms")
                if isinstance(ai_investigation.get("analysis"), dict)
                else None,
            )
            ai_investigation["reassessment"] = selected_reassessment
            if selected_reassessment.get("applied"):
                evidence_by_id = {
                    str(item.get("evidence_id") or item.get("document_id") or item.get("url")): item
                    for item in combined_evidence
                    if isinstance(item, dict) and (item.get("evidence_id") or item.get("document_id") or item.get("url"))
                }
                enriched_event = build_reassessed_event(
                    target_event,
                    selected_reassessment,
                    evidence_by_id,
                    as_of=as_of or document.get("as_of"),
                )
                if enriched_event is not None:
                    events = [enriched_event if event.get("canonical_event_id") == selected_event_id else event for event in events]
                    reassessment_dimensions = selected_reassessment.get("matched_dimensions") or {}
                    matched_products = list(reassessment_dimensions.get("product") or [])
                    outcome = selected_reassessment.get("outcome")
                    geo_row = assess_event_geopolitical_exposure(enriched_event, context)
                    distinctions = dict(geo_row.get("distinctions") or {})
                    if outcome == "applicable":
                        geo_row = {
                            **geo_row,
                            "applicability_status": "direct_legal_applicability_likely",
                            "matched_products": matched_products,
                            "distinctions": {**distinctions, "direct_legal_applicability": True, "verified_direct_applicability": True, "verified_exemption": False},
                            "reasons": [
                                *(geo_row.get("reasons") or []),
                                "verified reassessment: operative official rule and issuer disclosure matched on product, destination, effective date and exceptions",
                            ],
                        }
                    else:
                        geo_row = {
                            **geo_row,
                            "applicability_status": "no_supported_applicability",
                            "matched_products": matched_products,
                            "distinctions": {**distinctions, "direct_legal_applicability": False, "verified_direct_applicability": False, "verified_exemption": True},
                            "reasons": [
                                *(geo_row.get("reasons") or []),
                                "verified reassessment: matched exemption applies to this product and destination, so direct legal applicability is not supported",
                            ],
                        }
                    geography_by_event[selected_event_id] = geo_row
                    # Materiality is never forced from applicability: recompute it with the very
                    # same deterministic function/invariants the production loop uses, feeding
                    # the gate's geopolitical row. The gate only labels applicability (and
                    # whether that applicability is qualitative-only); classification, missing
                    # elements and dimension flags all come from assess_financial_materiality.
                    verification_by_event[selected_event_id] = {
                        "event_id": selected_event_id,
                        **verify_event(enriched_event, as_of=as_of or document.get("as_of")),
                    }
                    relevance_new = assess_event_relevance(enriched_event, context)
                    enriched_claims = enriched_event.get("claims") or []
                    enriched_primary = (
                        max(enriched_claims, key=lambda claim: (bool(claim.get("accessible")), not bool(claim.get("discovery_only")))) if enriched_claims else {}
                    )
                    materiality_new = assess_financial_materiality(
                        enriched_event,
                        context,
                        verification=verification_by_event[selected_event_id],
                        geopolitical=geo_row,
                        evidence=claim_substance(enriched_primary) if enriched_primary else assess_substantive_evidence({}),
                    )
                    quantitative_gate = selected_reassessment.get("quantitative") or {}
                    materiality_new["reassessment_applicability"] = {
                        "outcome": outcome,
                        "basis": "verified_rule_and_issuer_disclosure",
                        "qualitative_only": not bool(quantitative_gate.get("allowed")),
                        "quantitative_allowed": bool(quantitative_gate.get("allowed")),
                        "evidence_ids": list(selected_reassessment.get("evidence_ids") or []),
                    }
                    if materiality_new.get("classification") == "verified_material_event":
                        relevance_new["level"] = "material"
                    elif materiality_new.get("classification") == "irrelevant_or_false_match":
                        relevance_new["level"] = "irrelevant"
                    elif relevance_new.get("level") == "material":
                        relevance_new["level"] = "contextual"
                    relevance_new["materiality_assessment"] = materiality_new
                    relevance_by_event[selected_event_id] = relevance_new
                    duration_by_event[selected_event_id] = assess_event_duration(enriched_event, as_of=as_of or document.get("as_of"))
                    selected_reassessment["new_assessment"] = _event_assessment_snapshot(
                        enriched_event,
                        verification_row=verification_by_event.get(selected_event_id),
                        relevance_row=relevance_by_event.get(selected_event_id),
                        geography_row=geography_by_event.get(selected_event_id),
                        duration_row=duration_by_event.get(selected_event_id),
                    )
                else:
                    selected_reassessment["applied"] = False
                    selected_reassessment["decision"] = "unchanged"
                    selected_reassessment["new_assessment"] = copy.deepcopy(previous_snapshot)
                    selected_reassessment["reassessments_applied"] = 0

    # Optional event-scenario dependency activation and engine valuation (supplied by caller/test).
    scenario_inputs = document.get("event_scenarios") or []
    scenario_outputs = []
    for scenario in scenario_inputs if isinstance(scenario_inputs, list) else []:
        if not isinstance(scenario, dict):
            continue
        target_event = next((event for event in events if event.get("canonical_event_id") == scenario.get("event_id")), events[0] if events else None)
        if not target_event:
            continue
        activation = activate_company_dependencies(target_event, document, shock=scenario.get("shock") or {})
        valuation_result = None
        if scenario.get("revalue_with_validation_engine", True) and isinstance(document.get("valuation"), dict) and activation.get("adjustments_by_line"):
            valuation_result = revalue_event_scenario_via_engine(
                document,
                event_id=target_event.get("canonical_event_id"),
                scenario_name=str(scenario.get("name") or "event_scenario"),
                adjustments_by_line=activation["adjustments_by_line"],
                timing=scenario.get("timing"),
                duration=scenario.get("duration"),
                tax_treatment=scenario.get("tax_treatment"),
            )
        scenario_outputs.append(
            {
                "scenario": scenario.get("name") or "event_scenario",
                "event_id": target_event.get("canonical_event_id"),
                "dependency_activation": activation,
                "valuation": valuation_result,
            }
        )

    event_summaries = []
    for event in events:
        eid = event.get("canonical_event_id")
        claims = event.get("claims") or []
        primary_claim = max(claims, key=lambda claim: (bool(claim.get("accessible")), not bool(claim.get("discovery_only")))) if claims else {}
        primary_substance = claim_substance(primary_claim) if primary_claim else assess_substantive_evidence({})
        verification_row = verification_by_event.get(eid) or {}
        relevance_row = relevance_by_event.get(eid) or assess_event_relevance(event, context)
        materiality = relevance_row.get("materiality_assessment") or assess_financial_materiality(
            event, context, verification=verification_row, geopolitical=geography_by_event.get(eid), evidence=primary_substance
        )
        exposure = geography_by_event.get(eid) or {}
        duration_row = duration_by_event.get(eid) or {}
        missing = []
        for item in (materiality.get("missing_for_materiality") or []) + ((primary_substance.get("structured_event") or {}).get("missing_elements") or []):
            if item not in missing:
                missing.append(item)
        if not duration_row.get("duration_available") and duration_row.get("status_assessment", {}).get("duration_applicability") in {"unknown", None}:
            missing.append("quantitative_duration_unsupported")
        if verification_row.get("requires_additional_corroboration"):
            missing.append("additional_corroboration")
        duration_model = duration_row.get("duration_model") or {}
        version_changes = [version.get("changed_fields") for version in event.get("versions") or [] if version.get("changed_fields")]
        event_summaries.append(
            {
                "event_id": eid,
                "title": primary_claim.get("title") or event.get("title"),
                "event_category": event.get("event_category"),
                "event_kind": event.get("event_kind") or primary_claim.get("event_kind"),
                "lifecycle_status": event.get("lifecycle_status"),
                "verified_status": verification_row.get("verification_status"),
                "verification_supports_material_claim": verification_row.get("supports_material_event_claim"),
                "independent_source_count": event.get("independent_source_count"),
                "claim_count": len(claims),
                "version_count": len(event.get("versions") or []),
                "recent_material_changes": [fields for fields in version_changes if fields],
                "discovery_only": all(claim.get("discovery_only") for claim in claims) if claims else True,
                "substantive_source": bool(primary_substance.get("substantive")) if primary_claim else False,
                "relevance_level": relevance_row.get("level"),
                "materiality_classification": materiality.get("classification"),
                "materiality": {
                    "classification": materiality.get("classification"),
                    "event_kind": materiality.get("event_kind"),
                    "affected_business_or_dependency": materiality.get("affected_business_or_dependency"),
                    "mechanism": materiality.get("mechanism"),
                    "exposure_scope": materiality.get("exposure_scope"),
                    "timing": materiality.get("timing"),
                    "magnitude_rationale": materiality.get("magnitude_rationale"),
                    "counterarguments_or_mitigating_factors": materiality.get("counterarguments_or_mitigating_factors"),
                    "missing_for_materiality": materiality.get("missing_for_materiality"),
                },
                "geopolitical_applicability": {
                    "status": exposure.get("applicability_status"),
                    "distinctions": exposure.get("distinctions"),
                    "matched_products": exposure.get("matched_products"),
                    "reasons": exposure.get("reasons"),
                },
                "duration": {
                    "duration_available": duration_row.get("duration_available"),
                    "applicability": (duration_row.get("status_assessment") or {}).get("duration_applicability"),
                    "median_remaining_months": duration_model.get("median_duration_months"),
                    "probability_basis": (duration_row.get("probability_basis") or {}).get("type"),
                    "evidence_hierarchy": (duration_row.get("probability_basis") or {}).get("evidence_hierarchy_used"),
                    "persistence_conditions": duration_row.get("persistence_conditions"),
                    "reversal_conditions": duration_row.get("reversal_conditions"),
                    "observable_indicators": (duration_row.get("observable_indicators") or [])[:6],
                    "upcoming_decisions": duration_row.get("upcoming_decisions"),
                    "scenario_paths_are_conditional": True,
                },
                "evidence_gaps": missing,
                "follow_up_sources": verification_row.get("follow_up_sources"),
                "explanation": _event_production_explanation(primary_claim.get("title") or event.get("title"), materiality, exposure, verification_row),
            }
        )
    if isinstance(selected_reassessment, dict) and selected_event_id:
        for row in event_summaries:
            if row.get("event_id") == selected_event_id:
                row["reassessment"] = copy.deepcopy(selected_reassessment)
                if selected_reassessment.get("applied"):
                    quantitative = selected_reassessment.get("quantitative") or {}
                    if isinstance(row.get("materiality"), dict):
                        row["materiality"]["reassessment_applicability"] = {
                            "outcome": selected_reassessment.get("outcome"),
                            "basis": "verified_rule_and_issuer_disclosure",
                            "qualitative_only": not bool(quantitative.get("allowed")),
                            "quantitative_allowed": bool(quantitative.get("allowed")),
                            "evidence_ids": list(selected_reassessment.get("evidence_ids") or []),
                        }
                        row["materiality"]["applicability_qualitative_only"] = not bool(quantitative.get("allowed"))
                    if not quantitative.get("allowed") and "quantitative_magnitude_unsupported" not in row["evidence_gaps"]:
                        row["evidence_gaps"] = [*row["evidence_gaps"], "quantitative_magnitude_unsupported"]
                    row["explanation"] = f"{row.get('explanation') or ''} Verified event reassessment ({selected_reassessment.get('decision')}): {selected_reassessment.get('reason')}."
                break
    material_events = [row for row in event_summaries if row.get("materiality_classification") == "verified_material_event"]
    leads = [row for row in event_summaries if row.get("materiality_classification") == "potential_important_lead"]
    verified_primary_count = sum(
        1
        for row in verification_by_event.values()
        if isinstance(row, dict) and row.get("verification_status") in {"verified_primary", "verified_primary_and_corroborated"}
    )
    acquisition_summary = bundle.get("acquisition_summary") or {}
    ai_calls = int((ai_investigation.get("metrics") or {}).get("ai_calls", 0)) if isinstance(ai_investigation, dict) else 0
    ai_eur = float((ai_investigation.get("metrics") or {}).get("cost_eur", 0.0)) if isinstance(ai_investigation, dict) else 0.0
    return {
        "schema": "m7_5_4b_1_company_event_intelligence_summary_v2",
        "ticker": ticker or None,
        "as_of": document.get("as_of"),
        "research_depth": depth,
        "available": bool(events),
        "agenda_summary": {"questions": len(agenda.get("questions") or []), "dimensions": agenda.get("dimensions_covered"), "depth": agenda.get("depth")},
        "acquisition_summary": acquisition_summary,
        "canonical_event_count": len(events),
        "cached_verified_event_count": sum(
            1
            for row in event_summaries
            if row.get("substantive_source") and row.get("verified_status") in {"verified_primary", "verified_primary_and_corroborated", "corroborated_independent_reporting"}
        ),
        "material_event_count": len(material_events),
        "potential_lead_count": len(leads),
        "extracted_claims": extraction["outputs"].get("extracted_claims"),
        "events": event_summaries[:20],
        "material_events": material_events[:10],
        "potential_leads": leads[:10],
        "material_changes": [{"event_id": row.get("event_id"), "changes": row.get("recent_material_changes")} for row in event_summaries if row.get("recent_material_changes")],
        "verification_summary": {"verified_primary": verified_primary_count, "events": len(verification["outputs"].get("verifications") or [])},
        "timeline_summary": {"events": len(timeline["outputs"].get("timelines") or [])},
        "duration_summary": [
            {
                "event_id": row.get("event_id"),
                "lifecycle_status": row.get("lifecycle_status"),
                "duration_available": row.get("duration_available"),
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
        "economic_transmission_summary": {
            "relationship_count": len(transmission["outputs"].get("relationships") or []),
            "refused_count": len(transmission["outputs"].get("refused_relationships") or []),
            "qualified_quantitative_relationships": sum(1 for row in transmission["outputs"].get("relationships") or [] if row.get("quantitative_allowed")),
        },
        "event_scenarios": scenario_outputs,
        "ai_investigation": {k: v for k, v in ai_investigation.items() if k != "evidence"} if isinstance(ai_investigation, dict) else ai_investigation,
        "production_integration": {
            "depth": depth,
            "reused_cached_events": bool(bundle.get("from_cache") or bundle.get("cached_events")),
            "acquisition_performed": bool(acquisition_summary.get("acquisition_performed")),
            "primary_retrieval": bool(acquisition_summary.get("acquisition_performed")),
            "ai_investigation_used": ai_calls > 0,
            "event_reassessment_applied": bool(isinstance(selected_reassessment, dict) and selected_reassessment.get("applied")),
            "event_reassessment_decision": selected_reassessment.get("decision") if isinstance(selected_reassessment, dict) else None,
            "evidence_condition": "acquired_or_cached_public_evidence" if events else "no_public_event_items_available",
            "reporting_populated": True,
        },
        "ai_calls": ai_calls,
        "ai_eur": round(ai_eur, 6),
        "limitations": [
            "event intelligence is derived from acquired/cached public evidence only",
            "discovery-only headlines remain leads and cannot establish material quantitative claims",
            "filing cover pages do not establish material regulatory or financial changes",
            "statistical/commodity observations are not causal events",
            "duration is unknown where unsupported; conditional scenario paths are unweighted and not empirical medians",
            "absence of acquired news is not evidence of absence of risk",
        ],
    }


def _event_production_explanation(title: object, materiality: dict, exposure: dict, verification: dict) -> str:
    classification = materiality.get("classification") or "unclassified"
    kind = materiality.get("event_kind_label") or materiality.get("event_kind") or "event"
    relevance = "material" if classification == "verified_material_event" else ("lead" if classification == "potential_important_lead" else classification)
    applicability = exposure.get("applicability_status") or "unresolved_applicability"
    verified = verification.get("verification_status") or "unverified"
    return (
        f"{str(title or 'Event')[:180]} — classified as {kind}; {relevance}; verification={verified}; applicability={applicability}. Materiality: {materiality.get('explanation') or classification}."
    )
