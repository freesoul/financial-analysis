"""Production news and event pipeline runners.

The standalone ``invest news`` and ``invest events`` commands and the automatic
portfolio analysis news/event refresh share these helpers so both paths use the
same bounded source acquisition, cache files, event stages and registry.
"""

from __future__ import annotations

import json
import os
from datetime import date, timedelta
from pathlib import Path

from .. import progress
from ..config import env
from ..data.http import CachedHttpClient, offline_mode_requested
from ..data.policies import DEFAULT_PROVIDER_POLICIES
from .event_intelligence import build_research_agenda, company_context
from .event_pipeline import (
    economic_transmission_stage,
    event_deduplication_stage,
    event_duration_stage,
    event_extraction_stage,
    event_timeline_stage,
    event_verification_stage,
    geopolitical_exposure_stage,
    news_relevance_stage,
    thesis_changes_stage,
)
from .event_registry import EventRegistry
from .event_sources import acquire_source_bundle

DEFAULT_EVENT_CACHE_DIR = Path(".cache/invest/events")
NEWS_PIPELINE_SCHEMA = "m7_5_4b_news_command_v1"
EVENTS_PIPELINE_SCHEMA = "m7_5_4b_events_command_v1"
EVENTS_CACHE_SCHEMA = "m7_5_4b_events_cache_v1"
PORTFOLIO_REFRESH_SCHEMA = "portfolio_news_events_refresh_v1"


def _text(value) -> str:
    return str(value).strip() if value is not None else ""


def event_requests_for(
    ticker: str,
    queries: list[str],
    *,
    cik: str | None,
    as_of: str,
    days: int = 30,
    max_records: int = 20,
) -> list[dict]:
    """Build the bounded per-ticker news/event acquisition request list."""
    requests: list[dict] = []
    for query in queries[:2] or [f'"{ticker}" regulator OR tariff OR export controls OR supply OR competition']:
        requests.append({"source_id": "gdelt", "query": query, "days": days, "max_records": max_records})
        requests.append({"source_id": "google_news_rss", "query": query, "max_items": max_records})
        requests.append({"source_id": "federal_register", "query": query, "days": max(days, 30), "per_page": min(max_records, 20)})
    requests.append({"source_id": "federal_reserve", "limit": 10})
    requests.append({"source_id": "ecb", "limit": 10})
    try:
        as_of_date = date.fromisoformat(str(as_of)[:10])
    except ValueError:
        as_of_date = date.today()
    requests.append({"source_id": "finnhub", "symbol": ticker.upper(), "from_date": (as_of_date - timedelta(days=days)).isoformat(), "to_date": as_of_date.isoformat()})
    if cik:
        requests.append({"source_id": "sec_edgar", "cik": cik, "days": max(days, 90), "max_filings": min(max_records, 20)})
    return requests


def _event_http_client(cache_dir: Path) -> CachedHttpClient:
    user_agent = "PersonalResearchInvest/0.1"
    contact = env("SEC_USER_AGENT_CONTACT")
    if contact and "@" in contact:
        user_agent = f"PersonalResearchInvest/0.1 (contact: {contact})"
    return CachedHttpClient(cache_dir=cache_dir, user_agent=user_agent, min_interval_seconds=0.2, policies=DEFAULT_PROVIDER_POLICIES)


def acquire_live_event_bundle(
    *,
    ticker: str,
    queries: list[str],
    cache_dir: str | Path,
    as_of: str,
    document: dict | None = None,
    cik: str | None = None,
    http=None,
    clear_offline_env: bool = False,
) -> dict:
    """Acquire a bounded public source bundle and persist the shared news cache file."""
    cache = Path(cache_dir)
    document = document if isinstance(document, dict) else {}
    identity = document.get("identity") if isinstance(document.get("identity"), dict) else {}
    resolved_cik = cik or identity.get("cik") or identity.get("canonical_cik") or document.get("cik")
    if clear_offline_env:
        os.environ.pop("INVEST_OFFLINE", None)
    client = http if http is not None else _event_http_client(cache)
    bundle = acquire_source_bundle(
        http=client,
        requests=event_requests_for(ticker, queries, cik=str(resolved_cik) if resolved_cik else None, as_of=as_of),
        as_of=as_of,
    )
    cache.mkdir(parents=True, exist_ok=True)
    acquisition_payload = {
        "schema": "m7_5_4b_news_acquisition_command_v1",
        "mode": "ACQUIRE_LIVE",
        "ticker": ticker.upper(),
        "as_of": as_of,
        "cache_dir": str(cache),
        "source_acquisition": bundle,
    }
    target = cache / f"{ticker.lower()}_news_acquisition.json"
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(acquisition_payload, indent=2, default=str) + "\n", encoding="utf-8")
    tmp.replace(target)
    return bundle


def load_cached_event_bundle(ticker: str, cache_dir: str | Path) -> dict | None:
    """Load a previously persisted per-ticker news acquisition and/or events cache."""
    cache = Path(cache_dir)
    events_payload: dict | None = None
    events_path = cache / f"{ticker.lower()}_events.json"
    if events_path.exists():
        parsed = json.loads(events_path.read_text(encoding="utf-8"))
        if isinstance(parsed, dict) and isinstance(parsed.get("events"), list):
            events_payload = parsed
    path = cache / f"{ticker.lower()}_news_acquisition.json"
    if path.exists():
        payload = json.loads(path.read_text(encoding="utf-8"))
        acquisition = payload.get("source_acquisition") if isinstance(payload, dict) else None
        if isinstance(acquisition, dict):
            result = {
                "as_of": payload.get("as_of") or acquisition.get("as_of"),
                "source_acquisition": acquisition,
                "documents": acquisition.get("items") or [],
            }
            if events_payload is not None:
                result["events"] = events_payload.get("events")
                result["thesis_changes"] = events_payload.get("thesis_changes")
                result["events_as_of"] = events_payload.get("as_of")
            return result
    if events_payload is not None:
        return {
            "as_of": events_payload.get("as_of"),
            "events": events_payload.get("events"),
            "thesis_changes": events_payload.get("thesis_changes"),
            "source_acquisition": events_payload.get("source_acquisition"),
        }
    return None


def _news_payload(
    ticker: str,
    *,
    as_of: str,
    agenda: dict,
    bundle: dict | None,
    live: bool,
    cache_dir: Path,
) -> dict:
    items = (bundle or {}).get("documents") or (bundle or {}).get("items") or []
    acquisition = (bundle or {}).get("source_acquisition") or {}
    source_results = []
    for result in acquisition.get("results") or []:
        if not isinstance(result, dict):
            continue
        source_results.append(
            {
                "source_id": result.get("source_id"),
                "status": result.get("status"),
                "request": result.get("query") or result.get("symbol") or result.get("cik") or result.get("series_id"),
                "request_url": result.get("request_url"),
                "http_status": result.get("http_status"),
                "http_attempts": result.get("http_attempts"),
                "http_successes": result.get("http_successes"),
                "item_count": len(result.get("items") or []),
                "limitations": result.get("limitations"),
                "error": result.get("error"),
            }
        )
    return {
        "schema": NEWS_PIPELINE_SCHEMA,
        "ticker": ticker,
        "mode": "ACQUIRE_LIVE" if live else "ACQUIRE_CACHE_ONLY",
        "as_of": as_of,
        "cache_dir": str(cache_dir),
        "research_agenda": agenda,
        "source_acquisition_summary": acquisition.get("summary"),
        "source_results": source_results,
        "item_count": len(items),
        "items": [
            {
                "title": item.get("title"),
                "source_id": item.get("source_id"),
                "source_tier": item.get("source_tier"),
                "publisher": item.get("publisher"),
                "published_at": item.get("published_at"),
                "discovery_only": item.get("discovery_only"),
                "url": item.get("url"),
                "claim_type": (item.get("quality") or {}).get("claim_type"),
                "evidence_status": (item.get("quality") or {}).get("evidence_status"),
            }
            for item in items[:50]
        ],
        "ai_calls": 0,
        "ai_eur": 0.0,
        "limitations": [
            "news is discovery/qualitative evidence until underlying primary documents establish a claim",
            "absence of acquired news is not evidence of absence of risk",
        ],
    }


def _events_payload(
    ticker: str,
    *,
    as_of: str,
    document: dict,
    bundle: dict,
    live: bool,
) -> tuple[dict, dict]:
    stage_document = {**document, "event_bundle": bundle}
    progress.step("extracting and deduplicating events")
    extraction = event_extraction_stage(stage_document)
    cached_events = bundle.get("events") if isinstance(bundle.get("events"), list) and bundle.get("events") else None
    if cached_events and not (bundle.get("documents") or bundle.get("items")):
        dedup = {
            "outputs": {
                "events": cached_events,
                "canonical_event_count": len(cached_events),
                "deduplication": {"summary": {"events_reused_from_cache": len(cached_events)}},
            }
        }
    else:
        dedup = event_deduplication_stage(stage_document)
    events = dedup["outputs"]["events"]
    stage_document = {**stage_document, "event_bundle": {**bundle, "events": events}}
    progress.step("verifying events, timelines and duration")
    verification = event_verification_stage(stage_document)
    timeline = event_timeline_stage(stage_document)
    duration = event_duration_stage(stage_document)
    progress.step("assessing geopolitical exposure, transmission and thesis relevance")
    geography = geopolitical_exposure_stage(stage_document)
    relevance = news_relevance_stage(stage_document)
    transmission = economic_transmission_stage(stage_document)
    thesis = thesis_changes_stage(stage_document)
    payload = {
        "schema": EVENTS_PIPELINE_SCHEMA,
        "ticker": ticker,
        "as_of": as_of,
        "mode": "ACQUIRE_LIVE" if live else "ACQUIRE_CACHE_ONLY",
        "event_count": len(events),
        "events": [
            {
                "event_id": event.get("canonical_event_id"),
                "event_category": event.get("event_category"),
                "lifecycle_status": event.get("lifecycle_status"),
                "summary": (event.get("claims") or [{}])[0].get("title"),
                "independent_source_count": event.get("independent_source_count"),
                "versions": len(event.get("versions") or []),
            }
            for event in events
        ],
        "extraction": extraction["outputs"],
        "deduplication": dedup["outputs"]["deduplication"],
        "verification": verification["outputs"],
        "timeline": timeline["outputs"],
        "duration": duration["outputs"],
        "geopolitical_exposure": geography["outputs"],
        "relevance": relevance["outputs"],
        "economic_transmission": {"relationships": len(transmission["outputs"]["relationships"]), "graphs": len(transmission["outputs"]["transmission_graphs"])},
        "thesis_changes": thesis["outputs"],
        "ai_calls": 0,
        "ai_eur": 0.0,
        "limitations": [
            "events are conditional on acquired/cached evidence",
            "discovery-only headlines cannot establish material quantitative claims",
            "duration scenarios are unweighted unless explicitly supported",
        ],
    }
    return payload, events


def _persist_events_artifact(
    ticker: str,
    cache_dir: Path,
    *,
    as_of: str,
    payload: dict,
    events: list[dict],
    bundle: dict,
) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    target = cache_dir / f"{ticker.lower()}_events.json"
    document = {
        "schema": EVENTS_CACHE_SCHEMA,
        "ticker": ticker.upper(),
        "as_of": as_of,
        "mode": payload.get("mode"),
        "events": events,
        "source_acquisition": bundle.get("source_acquisition") or {},
        "event_count": len(events),
        "thesis_changes": payload.get("thesis_changes") or {},
    }
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(document, indent=2, default=str) + "\n", encoding="utf-8")
    tmp.replace(target)


def build_news_payload(
    ticker: str,
    *,
    as_of: str,
    depth: str = "standard",
    max_questions: int = 8,
    document: dict | None = None,
    cache_dir: str | Path = DEFAULT_EVENT_CACHE_DIR,
    live: bool = False,
    http=None,
    clear_offline_env: bool = False,
) -> dict:
    """Run the news pipeline (agenda, bounded acquisition/cache read) and return its payload."""
    ticker = _text(ticker).upper()
    cache = Path(cache_dir)
    document = document if isinstance(document, dict) else {}
    context = company_context(document)
    context.setdefault("company_id", ticker)
    context.setdefault("name", (document.get("identity") or {}).get("name") if isinstance(document.get("identity"), dict) else None)
    progress.step("building news research agenda")
    agenda = build_research_agenda(context, depth=depth, max_questions=int(max_questions or 8))
    queries = [question["query"] for question in agenda["questions"][:3]]
    progress.step("acquiring live public news evidence" if live else "loading cached news evidence")
    bundle = (
        acquire_live_event_bundle(
            ticker=ticker,
            queries=queries,
            cache_dir=cache,
            as_of=as_of,
            document=document,
            http=http,
            clear_offline_env=clear_offline_env,
        )
        if live
        else load_cached_event_bundle(ticker, cache)
    )
    return _news_payload(ticker, as_of=as_of, agenda=agenda, bundle=bundle, live=live, cache_dir=cache)


def build_events_payload(
    ticker: str,
    *,
    as_of: str,
    depth: str = "standard",
    document: dict | None = None,
    cache_dir: str | Path = DEFAULT_EVENT_CACHE_DIR,
    live: bool = False,
    http=None,
    persist: bool = False,
    registry: EventRegistry | None = None,
    clear_offline_env: bool = False,
) -> dict:
    """Run event extraction through thesis relevance and return the events command payload."""
    ticker = _text(ticker).upper()
    cache = Path(cache_dir)
    document = {**(document if isinstance(document, dict) else {}), "ticker": ticker}
    if live:
        progress.step("building event research agenda")
        agenda = build_research_agenda(company_context(document), depth=depth, max_questions=6)
        progress.step("acquiring live public event evidence")
        acquire_live_event_bundle(
            ticker=ticker,
            queries=[question["query"] for question in agenda["questions"][:3]],
            cache_dir=cache,
            as_of=as_of,
            document=document,
            http=http,
            clear_offline_env=clear_offline_env,
        )
    progress.step("loading cached event evidence")
    bundle = load_cached_event_bundle(ticker, cache) or {"as_of": as_of}
    payload, events = _events_payload(ticker, as_of=as_of, document=document, bundle=bundle, live=live)
    if persist:
        _persist_events_artifact(ticker, cache, as_of=as_of, payload=payload, events=events, bundle=bundle)
        claims = (payload.get("extraction") or {}).get("claims") or []
        if claims:
            event_registry = registry if registry is not None else EventRegistry(cache)
            event_registry.ingest_claims(claims, discovered_at=as_of)
    return payload


def event_document_for_issuer(issuer: dict, *, ticker: str, as_of: str, analysis: dict | None = None) -> dict:
    identity_source = issuer.get("resolved_identity") if isinstance(issuer.get("resolved_identity"), dict) else {}
    tickers = sorted(
        {
            ticker,
            _text(issuer.get("ticker")).upper(),
            _text(issuer.get("canonical_ticker")).upper(),
            *(_text(value).upper() for value in issuer.get("broker_tickers") or []),
        }
        - {""}
    )
    identity = {
        "ticker": ticker,
        "company_id": issuer.get("company_id") or issuer.get("issuer_id") or ticker,
        "name": issuer.get("canonical_name") or issuer.get("name") or identity_source.get("canonical_name") or ticker,
        "legal_name": issuer.get("canonical_name") or identity_source.get("canonical_name") or issuer.get("name"),
        "tickers": tickers,
        "cik": issuer.get("canonical_cik") or issuer.get("cik"),
    }
    if isinstance(analysis, dict):
        document = dict(analysis)
        merged_identity = dict(document.get("identity") if isinstance(document.get("identity"), dict) else {})
        merged_identity.update({key: value for key, value in identity.items() if value is not None})
        document["identity"] = merged_identity
        document.setdefault("ticker", ticker)
        document.setdefault("as_of", as_of)
        return document
    return {"ticker": ticker, "as_of": as_of, "identity": identity, "research": {}, "news_items": []}


def _analysis_library(analyses_dir, cache_root):
    if not analyses_dir and not cache_root:
        return None
    from ..redflags.portfolio_service import _AnalysisLibrary  # pylint: disable=import-outside-toplevel

    return _AnalysisLibrary(Path(analyses_dir) if analyses_dir else None, cache_root=Path(cache_root) if cache_root else None)


def _analysis_for_issuer(library, issuer: dict, ticker: str, *, as_of: str | None = None) -> dict | None:
    if library is None:
        return None
    as_of_dt = None
    if as_of:
        try:
            from datetime import datetime  # pylint: disable=import-outside-toplevel

            as_of_dt = datetime.fromisoformat(as_of)
        except ValueError:
            as_of_dt = None
    lookup = library.lookup(issuer, as_of_dt=as_of_dt)
    analysis = lookup.get("analysis") if isinstance(lookup, dict) else None
    return analysis if isinstance(analysis, dict) else None


def refresh_portfolio_news_events(
    issuers: list[dict] | tuple[dict, ...],
    *,
    as_of: str,
    offline: bool = True,
    depth: str = "standard",
    event_cache_dir: str | Path = DEFAULT_EVENT_CACHE_DIR,
    include_news: bool = True,
    include_events: bool = True,
    analyses_dir: str | Path | None = None,
    cache_root: str | Path | None = None,
) -> dict:
    """Refresh news/events for research-eligible portfolio holdings and return a compact summary.

    Online runs acquire bounded public evidence once per ticker and reuse it for both
    pipelines. Offline runs evaluate cached evidence only and never write shared caches.
    Individual ticker failures are isolated and reported without failing portfolio analysis.
    """
    cache = Path(event_cache_dir)
    depth = depth if depth in {"quick", "standard", "deep"} else "standard"
    live = bool(include_news or include_events) and not bool(offline) and not offline_mode_requested()
    normalize_issuers = [issuer for issuer in (issuers or []) if isinstance(issuer, dict)]
    selected: list[dict] = []
    skipped: list[dict] = []
    seen: set[str] = set()
    for issuer in normalize_issuers:
        ticker = _text(issuer.get("canonical_ticker") or issuer.get("ticker") or issuer.get("symbol")).upper()
        if not ticker:
            continue
        if issuer.get("research_eligible") is False or issuer.get("fund_like"):
            continue
        if issuer.get("identity_conflict") or issuer.get("identity_status") == "conflict":
            skipped.append({"ticker": ticker, "reason": "identity_conflict"})
            continue
        if ticker in seen:
            continue
        seen.add(ticker)
        selected.append({**issuer, "_ticker": ticker})
    registry = EventRegistry(cache) if live and include_events else None
    http = _event_http_client(cache) if live else None
    library = _analysis_library(analyses_dir, cache_root) if live else None
    summary = {
        "schema": PORTFOLIO_REFRESH_SCHEMA,
        "as_of": as_of,
        "mode": "live" if live else "cache_only",
        "depth": depth,
        "enabled": {"news": bool(include_news), "events": bool(include_events)},
        "processed": 0,
        "news_processed": 0,
        "events_processed": 0,
        "tickers": [],
        "skipped": skipped,
        "errors": [],
        "limitations": [
            "news acquisition is bounded and cached; absence of acquired news is not evidence of absence of risk",
            "offline/cache-only refresh reuses recorded news/event evidence and never contacts the network",
        ],
    }
    for issuer in selected:
        ticker = issuer["_ticker"]
        offline_bundle = None if live else load_cached_event_bundle(ticker, cache)
        if not live and offline_bundle is None:
            skipped.append({"ticker": ticker, "reason": "no_cached_news_events"})
            continue
        analysis = _analysis_for_issuer(library, issuer, ticker, as_of=as_of) if live else None
        document = event_document_for_issuer(issuer, ticker=ticker, as_of=as_of, analysis=analysis)
        row: dict = {"ticker": ticker, "issuer_id": issuer.get("issuer_id")}
        try:
            progress.step(f"refreshing news and events for {ticker}")
            bundle = None
            agenda = None
            if live:
                context = company_context(document)
                context.setdefault("company_id", ticker)
                context.setdefault("name", (document.get("identity") or {}).get("name") if isinstance(document.get("identity"), dict) else None)
                agenda = build_research_agenda(context, depth=depth, max_questions=8)
                initial_queries = [question["query"] for question in agenda.get("questions") or []][:3]
                bundle = acquire_live_event_bundle(ticker=ticker, queries=initial_queries, cache_dir=cache, as_of=as_of, document=document, http=http)
            else:
                bundle = offline_bundle
            if include_news:
                news_agenda = agenda
                if news_agenda is None:
                    context = company_context(document)
                    context.setdefault("company_id", ticker)
                    context.setdefault("name", (document.get("identity") or {}).get("name") if isinstance(document.get("identity"), dict) else None)
                    news_agenda = build_research_agenda(context, depth=depth, max_questions=8)
                news_payload = _news_payload(ticker, as_of=as_of, agenda=news_agenda, bundle=bundle, live=live, cache_dir=cache)
                row["news"] = {
                    "mode": news_payload.get("mode"),
                    "item_count": news_payload.get("item_count"),
                    "sources": len(news_payload.get("source_results") or []),
                }
                summary["news_processed"] += 1
            if include_events:
                event_bundle = bundle if bundle is not None else (load_cached_event_bundle(ticker, cache) or {"as_of": as_of})
                event_payload, events = _events_payload(ticker, as_of=as_of, document=document, bundle=event_bundle, live=live)
                if live:
                    _persist_events_artifact(ticker, cache, as_of=as_of, payload=event_payload, events=events, bundle=event_bundle)
                    claims = (event_payload.get("extraction") or {}).get("claims") or []
                    if claims and registry is not None:
                        registry.ingest_claims(claims, discovered_at=as_of)
                row["events"] = {
                    "mode": event_payload.get("mode"),
                    "event_count": event_payload.get("event_count"),
                    "material_events": sum(1 for event in events if event.get("event_category")),
                }
                summary["events_processed"] += 1
            summary["processed"] += 1
        except Exception as exc:  # pylint: disable=broad-exception-caught
            error = {"ticker": ticker, "error": f"{type(exc).__name__}: {str(exc)[:200]}"}
            row["error"] = error["error"]
            summary["errors"].append(error)
        summary["tickers"].append(row)
    return summary
