"""Controlled cold-cache research test for a genuinely unseen company (dynamic SEC identity resolution)."""

from __future__ import annotations

import re

from ..data.http import CachedHttpClient, sanitize_url
from ..errors import ProviderError, ValidationError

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
