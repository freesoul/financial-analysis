"""Generic evidence acquisition: SEC filings/releases/news, shared conditions, facts and bounded research planner rounds."""

# ruff: noqa: E501
# pylint: disable=duplicate-code,line-too-long

from __future__ import annotations

import hashlib
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from ..config import env, fixtures_dir
from ..data.http import CachedHttpClient
from ..dependencies.agent import plan_research
from ..dependencies.research import ResearchConfig, ResearchExecutor
from ..errors import ProviderError

FRED_SERIES_ALLOWED = {
    "DCOILBRENTEU": {"title": "Brent crude spot price", "units": "USD per barrel", "frequency": "daily"},
    "DJFUELUSGULF": {"title": "US Gulf Coast jet fuel spot price", "units": "USD per gallon", "frequency": "daily"},
    "DEXUSEU": {"title": "USD per EUR", "units": "USD per EUR", "frequency": "daily"},
    "DEXTAUS": {"title": "TWD per USD", "units": "TWD per USD", "frequency": "daily"},
    "DEXDNUS": {"title": "DKK per USD", "units": "DKK per USD", "frequency": "daily"},
    "DTWEXBGS": {"title": "Broad nominal USD index", "units": "index", "frequency": "daily"},
    "DGS10": {"title": "US 10-year Treasury yield", "units": "percent", "frequency": "daily"},
    "DFII10": {"title": "US 10-year TIPS real yield", "units": "percent", "frequency": "daily"},
    "BAMLH0A0HYM2": {"title": "US high-yield OAS", "units": "percent", "frequency": "daily"},
    "DGS2": {"title": "US 2-year Treasury yield", "units": "percent", "frequency": "daily"},
}
EVIDENCE_KIND_PRIORITY = {
    "filing_excerpt": 0,
    "earnings_release_excerpt": 1,
    "news_headline": 2,
    "shared_condition_event": 3,
    "shared_condition": 4,
    "peer_financial_metric": 5,
    "sec_company_fact": 6,
    "sec_company_fact_history": 7,
    "market_profile_observation": 8,
}
ROUTE_CATALOG = {
    "sec_filing_search": {"description": "SEC annual/interim/current filing bounded excerpts", "forms": ["10-K", "20-F", "10-Q", "8-K", "6-K"]},
    "sec_company_facts": {
        "description": "SEC companyfacts structured values",
        "metrics": ["revenue", "operating_income", "net_income", "operating_cash_flow", "assets", "total_debt", "capex", "pretax_income"],
    },
    "sec_earnings_release": {"description": "SEC 8-K Item 2.02 / 6-K earnings exhibits (bounded guidance acquisition)", "forms": ["8-K"]},
    "fred_series": {"description": "FRED/ALFRED vintage-aware statistical series", "series_ids": sorted(FRED_SERIES_ALLOWED)},
    "public_news_rss": {"description": "Public RSS news headlines/snippets (context only, not sole quantitative evidence)"},
    "shared_conditions": {"description": "Shared Milestone 3 macro/regulatory/sector conditions"},
}


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _fact_evidence(company_id: str, ticker: str, inputs: dict, history: list[dict], market: dict, reporting_currency: str) -> list[dict]:
    records = []
    actuals = inputs.get("actuals") or {}
    annual = inputs.get("annual_filing") or {}
    report_date = annual.get("report_date") or iso_today()
    for metric in (
        "revenue",
        "operating_income",
        "net_income",
        "pretax_income",
        "cash_tax_rate",
        "depreciation_amortization",
        "capex",
        "capex_intangible",
        "operating_cash_flow",
        "cash_and_equivalents",
        "short_term_investments",
        "total_debt",
        "lease_liabilities",
        "finance_lease_liabilities",
        "operating_lease_liabilities",
        "minority_interest",
        "preferred_stock",
        "stockholders_equity",
        "diluted_shares",
        "sbc",
        "interest_expense",
    ):
        value = actuals.get(metric)
        if value is None:
            continue
        text = f"{ticker} {metric} = {value:,.3f} {reporting_currency} million (or million shares) from SEC companyfacts annual period {report_date}; basis {actuals.get('share_basis') if metric in ('diluted_shares', 'shares_outstanding') else 'reported/derived'}."
        records.append(
            {
                "evidence_id": f"FACT_{ticker}_{metric.upper()}",
                "company_id": company_id,
                "kind": "sec_company_fact",
                "provider": "SEC EDGAR companyfacts",
                "publisher": f"SEC EDGAR / {inputs.get('entity_name') or ticker}",
                "source_url": (inputs.get("source_urls") or {}).get("companyfacts", ""),
                "locator": f"companyfacts metric {metric} period {report_date}",
                "available_at": annual.get("accepted_at") or report_date,
                "retrieved_at": inputs.get("retrieved_at", ""),
                "digest": (inputs.get("source_digests") or {}).get("companyfacts_sha256", ""),
                "rights": "SEC public filing facts; cached",
                "text": text,
                "metadata": {"numeric_use_allowed": True, "metric": metric, "period_end": report_date, "original_tag": ((inputs.get("facts") or {}).get(metric) or {}).get("original_tag")},
            }
        )
    if actuals.get("operating_expense") is None and actuals.get("revenue") is not None and actuals.get("operating_income") is not None:
        derived_opex = float(actuals["revenue"]) - float(actuals["operating_income"])
        if derived_opex > 0:
            text = f"{ticker} implied operating expense = revenue {actuals['revenue']:,.3f} minus operating income {actuals['operating_income']:,.3f} = {derived_opex:,.3f} {reporting_currency} million for annual period {report_date}; derived scale anchor, not a directly tagged expense."
            records.append(
                {
                    "evidence_id": f"FACT_{ticker}_OPERATING_EXPENSE",
                    "company_id": company_id,
                    "kind": "sec_company_fact",
                    "provider": "SEC EDGAR companyfacts (derived)",
                    "publisher": f"SEC EDGAR / {inputs.get('entity_name') or ticker}",
                    "source_url": (inputs.get("source_urls") or {}).get("companyfacts", ""),
                    "locator": f"derived revenue-minus-operating-income {report_date}",
                    "available_at": annual.get("accepted_at") or report_date,
                    "retrieved_at": inputs.get("retrieved_at", ""),
                    "digest": (inputs.get("source_digests") or {}).get("companyfacts_sha256", ""),
                    "rights": "Derived from SEC public filing facts; cached",
                    "text": text,
                    "metadata": {"numeric_use_allowed": True, "metric": "operating_expense", "derived": True, "period_end": report_date},
                }
            )
    for row in history[-4:]:
        metrics = row.get("metrics") or {}
        if metrics.get("revenue") is None:
            continue
        parts = [f"period {row.get('period_end')}"]
        for metric in ("revenue", "operating_income", "net_income", "capex", "operating_cash_flow"):
            if metrics.get(metric) is not None:
                parts.append(f"{metric}={metrics[metric]:,.2f}")
        text = f"{ticker} annual history: " + "; ".join(parts) + f" ({reporting_currency} million, SEC companyfacts)."
        records.append(
            {
                "evidence_id": f"FACT_{ticker}_HISTORY_{str(row.get('period_end')).replace('-', '')}",
                "company_id": company_id,
                "kind": "sec_company_fact_history",
                "provider": "SEC EDGAR companyfacts",
                "publisher": f"SEC EDGAR / {inputs.get('entity_name') or ticker}",
                "source_url": (inputs.get("source_urls") or {}).get("companyfacts", ""),
                "locator": f"annual history period {row.get('period_end')}",
                "available_at": str(row.get("period_end")),
                "retrieved_at": inputs.get("retrieved_at", ""),
                "digest": (inputs.get("source_digests") or {}).get("companyfacts_sha256", ""),
                "rights": "SEC public filing facts; cached",
                "text": text,
                "metadata": {"numeric_use_allowed": True, "period_end": row.get("period_end")},
            }
        )
    if market:
        text = f"Market listing observation for {ticker}: last price {market.get('price')} {market.get('price_currency')}; profile industry {market.get('industry')}; sector {market.get('sector')}; country {market.get('country')}; beta {market.get('beta')} (provider estimate); observation timestamp {market.get('retrieved_at')}."
        records.append(
            {
                "evidence_id": f"FACT_{ticker}_MARKET_PROFILE",
                "company_id": company_id,
                "kind": "market_profile_observation",
                "provider": "FMP",
                "publisher": "Financial Modeling Prep profile",
                "source_url": market.get("source_url", ""),
                "locator": f"profile {ticker} retrieved {market.get('retrieved_at')}",
                "available_at": market.get("retrieved_at", ""),
                "retrieved_at": market.get("retrieved_at", ""),
                "digest": market.get("sha256", ""),
                "rights": "Provider profile snapshot; cached",
                "text": text,
                "metadata": {"numeric_use_allowed": True, "not_for_forecast_anchoring": True},
            }
        )
    return records


def iso_today() -> str:
    """Return current UTC ISO date for metadata fallback."""
    return datetime.now(UTC).date().isoformat()


def _fmt_num(value, spec: str) -> str:
    """Format an optional number, rendering missing values explicitly rather than crashing."""
    try:
        return format(float(value), spec)
    except (TypeError, ValueError):
        return "n/a"


def _fmt_pct(value) -> str:
    try:
        return f"{float(value):.2%}"
    except (TypeError, ValueError):
        return "n/a"


def _peer_evidence(peers: dict) -> list[dict]:
    records = []
    for ticker, metrics in sorted((peers.get("peer_metrics") or {}).items()):
        if not metrics.get("included"):
            continue
        slug = ticker.lower()
        text = (
            f"Peer {ticker} ({metrics.get('name')}): annual period {metrics.get('period_end')}, reporting currency {metrics.get('reporting_currency')}, "
            f"accounting standard {metrics.get('accounting_standard')}, revenue {_fmt_num(metrics.get('revenue_m'), ',.1f')}, operating margin {_fmt_pct(metrics.get('operating_margin'))}, "
            f"revenue CAGR {metrics.get('revenue_cagr') if metrics.get('revenue_cagr') is None else f'{metrics.get(chr(114) + chr(101) + chr(118) + chr(101) + chr(110) + chr(117) + chr(101) + chr(95) + chr(99) + chr(97) + chr(103) + chr(114)):.2%}'}, "
            f"capex/revenue {metrics.get('capex_pct_revenue') if metrics.get('capex_pct_revenue') is None else f'{metrics.get(chr(99) + chr(97) + chr(112) + chr(101) + chr(120) + chr(95) + chr(112) + chr(99) + chr(116) + chr(95) + chr(114) + chr(101) + chr(118) + chr(101) + chr(110) + chr(117) + chr(101)):.2%}'}, "
            f"EV/EBITDA {metrics.get('ev_ebitda') if metrics.get('ev_ebitda') is None else f'{metrics.get(chr(101) + chr(118) + chr(95) + chr(101) + chr(98) + chr(105) + chr(116) + chr(100) + chr(97)):.1f}x'}, EV/EBIT {metrics.get('ev_ebit') if metrics.get('ev_ebit') is None else f'{metrics.get(chr(101) + chr(118) + chr(95) + chr(101) + chr(98) + chr(105) + chr(116)):.1f}x'}, "
            f"P/E {metrics.get('pe') if metrics.get('pe') is None else f'{metrics.get(chr(112) + chr(101)):.1f}x'}."
        )
        records.append(
            {
                "evidence_id": f"PEER_FACT_{ticker}",
                "company_id": slug,
                "kind": "peer_financial_metric",
                "provider": "SEC companyfacts + FMP profile",
                "publisher": f"SEC EDGAR / {metrics.get('name')} and FMP profile",
                "source_url": (metrics.get("source") or {}).get("profile_source") or "",
                "locator": f"peer {ticker} annual period {metrics.get('period_end')}",
                "available_at": str(metrics.get("period_end")),
                "retrieved_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
                "digest": "",
                "rights": "SEC public filings and provider profile snapshot; cached",
                "text": text,
                "metadata": {"numeric_use_allowed": True, "peer_ticker": ticker},
            }
        )
    return records


def _conditions_context(conditions: dict, market: dict) -> dict:
    sector = str(market.get("sector") or "").lower()
    sector_rows = conditions.get("sector_conditions") or {}
    relevant = {}
    sector_resolution = "no_sector_conditions"
    if isinstance(sector_rows, dict) and isinstance(sector_rows.get("sectors"), list):
        # Production shape: a list of sector rows keyed by sector_id/name. Match on canonical sector id or
        # name; never silently substitute the first few sectors when there is no match.
        from .research import _canonical_sector_id

        canonical = _canonical_sector_id(market.get("sector") or "")
        for row in sector_rows["sectors"]:
            row_id = str(row.get("sector_id") or "").lower()
            row_name = str(row.get("name") or "").lower()
            if canonical and (canonical == row_id or canonical in row_id or canonical in row_name):
                relevant[row.get("sector_id") or row_name] = row
                sector_resolution = "matched_canonical_sector"
                break
        if not relevant:
            sector_resolution = "unresolved_no_sector_match"
    elif isinstance(sector_rows, dict):
        for name, row in sector_rows.items():
            if sector and (sector in str(name).lower() or str(name).lower() in sector):
                relevant[name] = row
        sector_resolution = "matched_by_label" if relevant else "unresolved_no_sector_match"
    return {
        "as_of": conditions.get("as_of"),
        "macro_conditions": conditions.get("macro_conditions"),
        "regional_conditions": conditions.get("regional_conditions"),
        "risk_panels": conditions.get("risk_panels"),
        "event_duration": conditions.get("event_duration"),
        "sector_conditions": relevant,
        "sector_resolution": sector_resolution,
        "structured_inputs": conditions.get("structured_inputs"),
        "conditions_source": conditions.get("conditions_source"),
        "conditions_status": conditions.get("status"),
    }


def make_research_config(depth: str) -> ResearchConfig:
    """Build bounded research executor/planner configuration for quick/standard/deep depth.

    Annual reports (10-K/20-F) are frequently 10-25 MB of inline-XBRL HTML. A smaller byte
    ceiling silently skipped the entire annual filing at quick depth (and ASML's 20-F at
    standard depth), losing the business description, segment/geography notes and guidance.
    The document ceiling therefore accommodates complete primary annual reports while snippet
    extraction remains bounded.
    """
    depth = (depth or "standard").lower()
    if depth == "quick":
        return ResearchConfig(max_requests=4, max_items_per_request=3, max_news_items=2, max_http_requests=12, max_document_bytes=32_000_000, max_snippet_chars=1200)
    if depth == "deep":
        return ResearchConfig(max_requests=10, max_items_per_request=6, max_news_items=5, max_http_requests=28, max_document_bytes=48_000_000, max_snippet_chars=1600)
    return ResearchConfig(max_requests=7, max_items_per_request=4, max_news_items=3, max_http_requests=20, max_document_bytes=40_000_000, max_snippet_chars=1400)


def initial_research_requests(company_id: str, depth: str = "standard") -> list[dict]:
    """Return the mandatory generic evidence requests for business, guidance, risk, interim, news and dependencies.

    WP-D1: the existing (bounded) requests also cover segment revenue, geography, operating
    KPIs (ARR/RPO/bookings/subscription revenue), accounting-policy notes and guidance
    metrics. Coverage is widened through query terms/forms on the current requests only —
    the request count and per-request ``max_items`` budgets are unchanged, and every source
    route remains point-in-time below the executor's ``as_of`` cutoff.
    """
    base = [
        {
            "request_id": "business_segments",
            "source_route": "sec_filing_search",
            "company_id": company_id,
            "forms": ["10-K", "20-F"],
            "query_terms": [
                "business",
                "products",
                "services",
                "segments",
                "segment revenue",
                "revenue by segment",
                "geographic revenue",
                "revenue by geography",
                "customers",
                "competition",
                "market share",
                "accounting policies",
                "revenue recognition",
                "critical accounting estimates",
            ],
            "max_items": 6,
            "reason": "Understand business model, segment/geography mix, customers, competitive positioning and accounting-policy notes.",
            "expected_evidence": "segment revenue/geography mix, market position, competitive dynamics, accounting policy notes",
        },
        {
            "request_id": "management_governance",
            "source_route": "sec_filing_search",
            "company_id": company_id,
            "forms": ["10-K", "20-F"],
            "query_terms": ["management", "board", "governance", "compensation", "capital allocation", "buyback", "dividend", "shareholder"],
            "max_items": 4,
            "reason": "Assess management, governance, incentives and capital allocation.",
            "expected_evidence": "management discussion, capital returns, incentive/ownership facts",
        },
        {
            "request_id": "guidance",
            "source_route": "sec_filing_search",
            "company_id": company_id,
            "forms": ["10-K", "20-F", "10-Q", "8-K", "6-K"],
            "query_terms": [
                "guidance",
                "outlook",
                "expects",
                "full year",
                "fiscal year",
                "forecast",
                "target",
                "backlog",
                "ARR",
                "subscription revenue",
                "remaining performance obligations",
                "bookings",
                "segment revenue",
                "operating margin",
                "gross margin",
                "non-GAAP",
                "constant currency",
                "operating cash flow",
                "free cash flow",
                "capex",
                "share count",
            ],
            "max_items": 4,
            "max_filings": 3,
            "diversify_forms": True,
            "reason": "Compare management guidance and outlook (incl. ARR/RPO/bookings/segment and margin metrics) with historical delivery.",
            "expected_evidence": "guidance ranges/floors/ceilings by metric and basis, multi-year targets, backlog/visibility",
        },
        {
            "request_id": "red_flags_risk",
            "source_route": "sec_filing_search",
            "company_id": company_id,
            "forms": ["10-K", "20-F"],
            "query_terms": ["risk factors", "litigation", "regulatory", "investigation", "impairment", "restatement", "internal control", "tariff", "export control", "auditor"],
            "max_items": 6,
            "reason": "Identify financial, legal, governance and regulatory red flags and risk factors.",
            "expected_evidence": "material risks, controls, legal/regulatory exposures",
        },
        {
            "request_id": "interim_results",
            "source_route": "sec_filing_search",
            "company_id": company_id,
            "forms": ["10-Q", "8-K", "6-K"],
            "query_terms": ["revenue", "net sales", "operating income", "net income", "quarter", "first nine months", "interim", "outlook", "guidance", "ARR", "remaining performance obligations", "subscription revenue"],
            "max_items": 4,
            "max_filings": 2,
            "diversify_forms": True,
            "reason": "Acquire latest interim financial results and subsequent material developments.",
            "expected_evidence": "quarterly/period revenue, profit, guidance updates",
        },
        {
            "request_id": "dependency_sensitivities",
            "source_route": "sec_filing_search",
            "company_id": company_id,
            "forms": ["10-K", "20-F", "10-Q", "6-K"],
            "query_terms": [
                "foreign exchange",
                "exchange rate",
                "sensitivity",
                "interest rate",
                "tariff",
                "export control",
                "customer concentration",
                "purchase obligations",
                "supply",
                "capacity",
                "backlog",
                "geographic",
                "geographic revenue",
                "revenue by geography",
                "segment revenue",
                "revenue by segment",
                "gross margin",
                "operating margin",
                "ARR",
                "subscription revenue",
                "remaining performance obligations",
                "bookings",
                "utilization",
                "capacity utilization",
                "accounting policies",
                "revenue recognition",
            ],
            "max_items": 8,
            "reason": "Acquire company-specific quantified economic sensitivities, customer/supplier concentration and geographic/segment mix for dependency estimation.",
            "expected_evidence": "disclosed sensitivities, FX/tariff exposures, capacity/customer facts, segment/geographic mix",
        },
        {
            "request_id": "current_events",
            "source_route": "sec_filing_search",
            "company_id": company_id,
            "forms": ["8-K", "6-K"],
            "query_terms": ["results", "acquisition", "divestiture", "guidance", "regulatory", "tariff", "dividend", "buyback", "material"],
            "max_items": 4,
            "reason": "Capture subsequent material events after the latest annual filing.",
            "expected_evidence": "material 8-K/6-K disclosures",
        },
        {
            "request_id": "earnings_release",
            "source_route": "sec_earnings_release",
            "company_id": company_id,
            "query_terms": [
                "revenue",
                "operating income",
                "net income",
                "guidance",
                "outlook",
                "margin",
                "capex",
                "ARR",
                "subscription revenue",
                "remaining performance obligations",
                "bookings",
                "non-GAAP",
                "constant currency",
                "operating cash flow",
                "free cash flow",
                "share count",
            ],
            "max_items": 3,
            "reason": "Obtain latest earnings release facts for interim reconciliation and guidance (incl. operating KPIs).",
            "expected_evidence": "latest quarter results, operating KPI guidance and management outlook",
        },
        {
            "request_id": "company_news",
            "source_route": "public_news_rss",
            "company_id": company_id,
            "query_terms": ["tariff", "regulatory", "demand", "results", "partnership", "capacity", "China"],
            "max_items": 3,
            "reason": "Collect company-specific news and material developments; context only, not sole quantitative evidence.",
            "expected_evidence": "recent material developments and sentiment drivers",
        },
    ]
    if depth == "quick":
        # Bounded quick set: business_segments carries segment/geography/accounting terms,
        # interim_results carries guidance/8-K coverage, and dependency_sensitivities carries
        # operating-KPI terms — so quick still covers guidance without an extra request.
        return [base[0], base[1], base[4], base[5]]
    if depth == "deep":
        return base
    return base


def _catalog(company_id: str, identity: dict, peers: dict, annual_filing: dict | None = None) -> dict:
    companies = {
        company_id: {
            "name": identity.get("name") or company_id,
            "tickers": identity.get("tickers") or [identity.get("ticker")],
            "cik": str(identity.get("cik")),
            "known_filings": [annual_filing] if isinstance(annual_filing, dict) and annual_filing else [],
            "reporting_currency": "unknown",
            "region": "unknown",
            "sector_id": "unknown",
            "peer_ids": [],
            "aliases": [],
        }
    }
    for ticker, metrics in (peers.get("peer_metrics") or {}).items():
        if not metrics.get("cik"):
            continue
        companies[ticker.lower()] = {
            "name": metrics.get("name") or ticker,
            "tickers": [ticker],
            "cik": str(metrics["cik"]),
            "reporting_currency": metrics.get("reporting_currency") or "unknown",
            "region": "unknown",
            "sector_id": "unknown",
            "peer_ids": [],
            "aliases": [],
        }
    return {
        "snapshot_version": 1,
        "as_of_note": "Production generic research catalog; subject identity and peer links resolved dynamically, not fixture-specific.",
        "companies": companies,
        "routes": ROUTE_CATALOG,
        "fred_series_allowed": FRED_SERIES_ALLOWED,
    }


def _production_conditions(http: CachedHttpClient, as_of: datetime, market: dict, fixtures: Path) -> dict:
    """Acquire shared production conditions from dated observations only.

    Fallback hierarchy (never case-study fixtures in production):
      1. Fresh validated production cache — served by the CachedHttpClient (a cached FRED observation is
         returned without a live call, so a successful build from cache is indistinguishable from live).
      2. Live acquisition.
      3. Alternative provider where available — handled inside build_production_conditions (FRED-only
         regional fallback when companion providers are absent).
      4. Previously acquired production observations within stale-data policy — surfaced as
         ``ok_with_stale`` with ``stale_series``.
      5. Unavailable — an explicit ``status='unavailable'`` payload (not neutral, not a fixture).

    Demonstration/case-study fixtures are only ever used in explicit replay/test mode, never here.
    """
    try:
        from ..conditions.production import build_production_conditions  # local import to avoid cycle

        report = build_production_conditions(http, as_of, api_key=env("FRED_API_KEY"), market=market)
        if report.get("status") in {"ok", "ok_with_stale"}:
            report["conditions_source"] = "production_live"
            return report
        live_reason = report.get("reason")
    except (ProviderError, ValueError, KeyError, OSError) as exc:  # pragma: no cover - defensive
        live_reason = f"{type(exc).__name__}: {exc}"
    # Explicit unavailable payload: production must treat macro/sector as unknown, never neutral, and must
    # never substitute demonstration fixtures for missing current data.
    return {
        "status": "unavailable",
        "source": "production_live",
        "conditions_source": "production_unavailable",
        "as_of": as_of.isoformat(),
        "regional_conditions": {},
        "sector_conditions": {},
        "event_duration": {},
        "structured_inputs": {},
        "conditions_unavailable_reason": live_reason,
        "note": "Live production macro/sector conditions unavailable and no fresh cache; conditions are unknown (not neutral) and were NOT substituted with demonstration fixtures.",
    }


def run_initial_acquisition(
    *,
    company_id: str,
    identity: dict,
    financial_package: dict,
    peers: dict,
    market: dict,
    http: CachedHttpClient,
    as_of: datetime,
    depth: str = "standard",
    fixtures: Path | None = None,
) -> dict:
    """Acquire initial public evidence without AI plus shared conditions and structured facts."""
    fixtures = fixtures or fixtures_dir()
    config = make_research_config(depth)
    conditions = _production_conditions(http, as_of, market, fixtures)
    company_inputs = financial_package["company_inputs"]
    history = company_inputs.get("history", [])
    facts = _fact_evidence(company_id, str(identity.get("tickers", [identity.get("ticker")])[0]), company_inputs, history, market, financial_package["reporting_currency"])
    peer_facts = _peer_evidence(peers)
    catalog = _catalog(company_id, identity, peers, annual_filing=company_inputs.get("annual_filing"))
    requests = initial_research_requests(company_id, depth)
    # Shared conditions evidence is reused through the same executor route.
    requests.append(
        {
            "request_id": "shared_conditions",
            "source_route": "shared_conditions",
            "company_id": "global",
            "query_terms": [],
            "max_items": 4,
            "reason": "Shared macro, rates, geopolitical and sector conditions.",
            "expected_evidence": "macro/rates/regulatory/sector condition state",
        }
    )
    series_ids = ["DCOILBRENTEU", "DEXUSEU", "DTWEXBGS", "DGS10", "DFII10", "BAMLH0A0HYM2"]
    if financial_package["reporting_currency"] == "DKK":
        series_ids.append("DEXDNUS")
    elif financial_package["reporting_currency"] == "TWD":
        series_ids.append("DEXTAUS")
    requests.append(
        {
            "request_id": "shared_macro_series",
            "source_route": "fred_series",
            "company_id": "global",
            "series_ids": series_ids,
            "reason": "Shared macro, rates, FX and credit factors for economic dependency research (observed baselines for scenario paths).",
            "expected_evidence": "vintage-aware factor observations",
        }
    )
    executor = ResearchExecutor(http, fred_api_key=env("FRED_API_KEY"), config=replace(config, max_requests=len(requests) + 2), conditions_report=conditions, existing_evidence=facts + peer_facts)
    result = executor.execute(requests, catalog, as_of=as_of, company_id=company_id)
    evidence = [*facts, *peer_facts, *result.get("evidence", [])]
    # Deduplicate and prioritize primary filing/release evidence for model context windows.
    seen = set()
    deduped = []
    for record in sorted(evidence, key=lambda r: EVIDENCE_KIND_PRIORITY.get(r.get("kind"), 9)):
        if record["evidence_id"] in seen:
            continue
        seen.add(record["evidence_id"])
        deduped.append(record)
    context = {
        "company_id": company_id,
        "name": identity.get("name"),
        "tickers": identity.get("tickers") or [identity.get("ticker")],
        "cik": str(identity.get("cik")),
        "reporting_currency": financial_package["reporting_currency"],
        "valuation_currency": market.get("price_currency") or "USD",
        "notes": (
            "Generic production research context. Evidence acquired from SEC filings/releases, FRED, public RSS, companyfacts and peer facts. "
            "No pre-prepared company-specific fixture or assumption is used."
        ),
    }
    return {
        "evidence": deduped,
        "series": result.get("series", {}),
        "ledger": result.get("ledger", []),
        "research_meta": {
            "research_depth": depth,
            "config": config.to_dict(),
            "initial_request_count": len(requests),
            "initial_evidence_count": len(deduped),
            "external_http_calls": int(result.get("metrics", {}).get("external_calls", 0)) if isinstance(result.get("metrics"), dict) else None,
            "cache_metrics": result.get("metrics"),
        },
        "catalog": catalog,
        "company_context": context,
        "config": config,
        "conditions_report": conditions,
        "conditions_context": _conditions_context(conditions, market),
        "executor": executor,
        "evidence_by_id": {record["evidence_id"]: record for record in deduped},
    }


def run_planner_round(
    *,
    ai_client,
    acquisition: dict,
    gaps: list[str],
    depth: str,
    round_index: int = 1,
) -> dict:
    """Plan and execute one bounded recursive research round using the existing M5.1 planner/executor."""
    config = make_research_config(depth)
    # Planner sees a compact balanced slice; executor keeps full evidence set.
    rows = acquisition["evidence"]
    company_rows = [record for record in rows if record.get("company_id") == acquisition["company_context"]["company_id"]]
    evidence_slice = [
        *[record for record in company_rows if record.get("kind") in {"filing_excerpt", "earnings_release_excerpt", "news_headline"}][:12],
        *[record for record in company_rows if record.get("kind") == "sec_company_fact"][:8],
        *[record for record in rows if record.get("company_id") == "global"][:4],
    ][:24]
    plan = plan_research(
        ai_client,
        company=acquisition["company_context"],
        company_id=acquisition["company_context"]["company_id"],
        catalog=acquisition["catalog"],
        initial_evidence=evidence_slice,
        config=config,
        gaps=gaps,
    )
    requests = plan.get("plan", {}).get("research_requests", [])
    executed = {"evidence": [], "series": {}, "ledger": [], "source_urls": []}
    if requests:
        # executor was initialized with initial evidence; new evidence dedupe handled by caller.
        executed = acquisition["executor"].execute(
            requests, acquisition["catalog"], as_of=datetime.fromisoformat(acquisition["conditions_report"]["as_of"]), company_id=acquisition["company_context"]["company_id"]
        )
    new_evidence = []
    seen = {record["evidence_id"] for record in acquisition["evidence"]}
    for record in executed.get("evidence", []):
        if record["evidence_id"] in seen:
            continue
        seen.add(record["evidence_id"])
        new_evidence.append(record)
    acquisition["evidence"].extend(new_evidence)
    acquisition["evidence_by_id"].update({record["evidence_id"]: record for record in new_evidence})
    acquisition["series"].update(executed.get("series", {}))
    acquisition["ledger"].extend(executed.get("ledger", []))
    return {
        "round": round_index,
        "mode": plan.get("mode"),
        "assessment": plan.get("plan", {}).get("assessment"),
        "requests_planned": len(requests),
        "requests_executed": len(executed.get("ledger", [])),
        "new_evidence_count": len(new_evidence),
        "new_evidence_ids": [record["evidence_id"] for record in new_evidence],
        "ledger": executed.get("ledger", []),
        "rejected_requests": plan.get("rejected_requests", []),
        "call": plan.get("call"),
        "stop_conditions": plan.get("plan", {}).get("stop_conditions", []),
        "no_research_reason": plan.get("plan", {}).get("no_research_reason"),
    }
