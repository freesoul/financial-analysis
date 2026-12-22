"""Controlled cold-cache research test for a genuinely unseen company (dynamic SEC identity resolution)."""

from __future__ import annotations

import copy
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from ..artifacts import iso_utc
from ..cases.conditions_case import build_conditions_case_report
from ..company.ai import OpenAIClient
from ..config import env, fixtures_dir, sec_user_agent
from ..data.http import CachedHttpClient, sanitize_url
from ..errors import ProviderError, ValidationError
from .agent import plan_research
from .research import ResearchConfig, ResearchExecutor, load_research_catalog

SEC_COMPANY_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"


def fetch_sec_ticker_registry(http: CachedHttpClient) -> tuple[dict[str, dict], dict]:
    """Fetch and normalize SEC company_tickers.json for dynamic identity resolution."""
    response = http.get(SEC_COMPANY_TICKERS_URL, headers={"Accept": "application/json"})
    if response.status != 200:
        raise ProviderError(f"HTTP {response.status} fetching SEC company tickers")
    payload = response.json()
    entries = payload.values() if isinstance(payload, dict) else payload
    mapping: dict[str, dict] = {}
    for row in entries:
        ticker = str(row.get("ticker") or "").strip().upper()
        if not ticker:
            continue
        mapping[ticker] = {
            "ticker": ticker,
            "company_name": str(row.get("title") or ticker),
            "cik": str(row.get("cik_str") or row.get("cik") or "").strip(),
            "source_url": response.url,
        }
    return mapping, {
        "source_url": sanitize_url(response.url),
        "retrieved_at": response.retrieved_at.isoformat().replace("+00:00", "Z"),
        "sha256": response.sha256,
        "http_status": response.status,
        "from_cache": response.from_cache,
        "entry_count": len(mapping),
    }


def resolve_unseen_company(http: CachedHttpClient, ticker: str) -> dict:
    """Resolve ticker to SEC identity without any ticker-specific hard-coded company data."""
    registry, meta = fetch_sec_ticker_registry(http)
    normalized = str(ticker or "").strip().upper()
    if normalized not in registry:
        raise ValidationError(f"ticker {ticker!r} not found in SEC company_tickers registry")
    row = registry[normalized]
    company_id = re.sub(r"[^a-z0-9]+", "_", row["company_name"].lower()).strip("_")[:40] or normalized.lower()
    return {
        "company_id": company_id,
        "name": row["company_name"],
        "tickers": [normalized],
        "cik": row["cik"],
        "reporting_currency": "unknown",
        "region": "unknown",
        "sector_id": "unknown",
        "peer_ids": [],
        "aliases": [],
        "identity_source": {
            **meta,
            "source_url": sanitize_url(meta["source_url"]),
            "registry": "SEC company_tickers.json",
        },
    }


def run_cold_cache_research(
    *,
    ticker: str,
    as_of: datetime,
    fixtures: Path | None = None,
    ai_client: OpenAIClient | None = None,
    cache_dir: Path | None = None,
    planner_snapshot: dict | None = None,
    model: str = "gpt-6.1-terra",
    config: ResearchConfig | None = None,
) -> dict:
    """Run a cold-cache autonomous discovery test on a previously unseen issuer."""
    if as_of.tzinfo is None:
        raise ValidationError("as_of requires explicit timezone")
    as_of = as_of.astimezone(UTC)
    fixtures = fixtures or fixtures_dir()
    config = config or ResearchConfig(max_requests=6, max_items_per_request=4, max_news_items=2, max_http_requests=10)
    if cache_dir is None:
        cache_dir = Path(tempfile.mkdtemp(prefix="invest_cold_cache_"))
    cache_dir.mkdir(parents=True, exist_ok=True)
    pre_existing_files = list(cache_dir.rglob("*"))
    http = CachedHttpClient(cache_dir=cache_dir, user_agent=sec_user_agent(), min_interval_seconds=0.15)
    identity = resolve_unseen_company(http, ticker)
    company_id = identity["company_id"]
    catalog = copy.deepcopy(load_research_catalog(fixtures))
    catalog.setdefault("companies", {})[company_id] = {
        "name": identity["name"],
        "tickers": identity["tickers"],
        "cik": identity["cik"],
        "reporting_currency": identity["reporting_currency"],
        "region": identity["region"],
        "sector_id": identity["sector_id"],
        "peer_ids": [],
        "aliases": [],
    }
    company_context = {
        "company_id": company_id,
        "name": identity["name"],
        "tickers": identity["tickers"],
        "cik": identity["cik"],
        "reporting_currency": "unknown",
        "notes": (
            "No pre-populated company data. Identity resolved dynamically from SEC company_tickers.json; "
            "discover business model, financial statements, operating drivers and quantitative sensitivities from filings/statistics."
        ),
    }
    gaps = [
        "Identify the business model, reporting currency and latest annual/interim financial statements",
        "Acquire disclosed operating drivers and quantitative sensitivities where available",
        "Acquire relevant macro/commodity/industry series if economically material",
        "Record missing information and avoided/refused quantification gaps",
    ]
    if planner_snapshot is not None:
        plan_entry = {
            "company_id": company_id,
            "mode": "recorded_snapshot",
            "plan": planner_snapshot,
            "raw_assessment": planner_snapshot.get("assessment", {}),
            "rejected_requests": [],
            "call": {"role": f"research_planner:{company_id}", "ok": True, "error": "recorded_cold_cache_planner_snapshot"},
        }
    else:
        plan_entry = plan_research(
            ai_client,
            company=company_context,
            company_id=company_id,
            catalog=catalog,
            initial_evidence=[],
            config=config,
            gaps=gaps,
        )
    conditions = build_conditions_case_report(as_of=as_of, fixtures=fixtures)
    executor = ResearchExecutor(
        http,
        fred_api_key=env("FRED_API_KEY"),
        config=config,
        conditions_report=conditions,
        existing_evidence=[],
    )
    execution = executor.execute(plan_entry.get("plan", {}).get("research_requests", []), catalog, as_of=as_of, company_id=company_id)
    metrics = http.metrics()["totals"]
    return {
        "snapshot_version": 1,
        "test_type": "controlled_cold_cache_unseen_company_research",
        "as_of": iso_utc(as_of),
        "ticker": ticker.upper(),
        "company_id": company_id,
        "identity": identity,
        "cold_cache": {
            "cache_dir_was_empty": len(pre_existing_files) == 0,
            "cache_dir": str(cache_dir),
            "http_metrics": metrics,
        },
        "initial_evidence_count": 0,
        "planner": {
            "mode": plan_entry.get("mode"),
            "call": plan_entry.get("call"),
            "plan": plan_entry.get("plan"),
            "rejected_requests": plan_entry.get("rejected_requests", []),
        },
        "execution": execution,
        "source_record_count": len(execution.get("evidence", [])),
        "sources_retrieved": execution.get("sources_retrieved", []),
        "external_http_calls_observed": execution.get("cache_reuse", {}).get("external_calls", 0),
        "cache_hits_observed": execution.get("cache_reuse", {}).get("cache_hits", 0),
        "model": model,
        "limitations": [
            "Cold-cache test covers autonomous evidence discovery/acquisition and validation, not a full valuation of the unseen company.",
            "Search/evidence coverage depends on SEC filing vocabulary and planner query terms; missing fields remain explicit in evidence/ledger.",
        ],
    }
