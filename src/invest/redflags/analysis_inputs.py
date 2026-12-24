"""Milestone 7.2E — point-in-time company-analysis reconstruction for chronological demos.

For the thesis-monitoring and promise-ledger demonstrations we must analyse a company *as it
would have looked at an earlier cutoff*, using only evidence available then. The unified
``analyze_ticker`` pipeline accepts an ``as_of`` cutoff and respects it for SEC filings/quotes,
but it is heavy (dependency research, AI forecast proposals) and its external market tools are
not fully point-in-time safe for very old cutoffs.

This module provides a **lightweight, deterministic** reconstruction used for the
demonstration: it acquires the company's SEC facts up to the cutoff (already cached by the
production pipeline), extracts the canonical facts/history via the existing M2 extractors, and
returns the same ``{financial_package, market, identity, research}``-shaped dict the adapter
consumes. Nothing here is used in live analysis; it only feeds the historical demonstration.

All acquisition is read-only and public. When the network/cache cannot serve a cutoff, the
function returns ``None`` and the caller records the limitation.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, too-many-boolean-expressions, invalid-name, redefined-outer-name, chained-comparison, unused-argument, line-too-long

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

ANALYSES_DIR = Path(".cache/reports/research")


def _parse_cutoff(cutoff: str) -> datetime:
    raw = str(cutoff).strip()
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        dt = datetime.fromisoformat(raw[:10])
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _resolve_cik(ticker: str, http) -> str | None:
    """Resolve a ticker to CIK via the cached SEC ticker registry (offline-safe)."""
    try:
        from invest.dependencies.cold_start import resolve_unseen_company

        identity = resolve_unseen_company(http, ticker)
        return str(identity.get("cik")) if identity.get("cik") else None
    except Exception:  # pylint: disable=broad-except
        return None


def analysis_at_cutoff(ticker: str, cutoff: str, *, cache_root: Path | str | None = None, identity: dict | None = None, market: dict | None = None) -> dict | None:
    """Reconstruct a lightweight analysis dict for ``ticker`` using evidence available at ``cutoff``.

    Falls back to a cached full analysis when it was produced at/before the cutoff (its
    ``as_of`` respects the cutoff). Returns ``None`` when no point-in-time evidence is available.
    """
    as_of = _parse_cutoff(cutoff)
    cached = _load_cached_analysis(ticker, as_of)
    if cached is not None:
        return cached
    try:
        from invest.analysis.financials import acquire_financial_package
        from invest.config import load_dotenv, sec_user_agent
        from invest.data.http import CachedHttpClient

        load_dotenv()
        cache_dir = Path(cache_root) if cache_root else Path(".cache/invest/analyze") / ticker.lower()
        cache_dir.mkdir(parents=True, exist_ok=True)
        http = CachedHttpClient(cache_dir=cache_dir, user_agent=sec_user_agent(), min_interval_seconds=0.12)
        resolved_identity = identity or _resolve_cik_identity(ticker, http)
        if not resolved_identity or not resolved_identity.get("cik"):
            return None
        snapshot = market or _safe_market(ticker, http, resolved_identity, as_of)
        if not snapshot:
            snapshot = {
                "ticker": ticker.upper(),
                "price_currency": "USD",
                "currency": "USD",
                "price": None,
                "company_name": resolved_identity.get("name"),
                "sector": "unknown",
                "industry": "unknown",
                "country": "United States",
            }
        financial_package = acquire_financial_package(
            ticker=ticker,
            cik=resolved_identity["cik"],
            identity_name=resolved_identity.get("name") or ticker,
            market=snapshot,
            http=http,
            as_of=as_of,
            allow_fmp=False,
        )
        return {
            "mode": "point_in_time_reconstruction",
            "as_of": as_of.isoformat(),
            "ticker": ticker.upper(),
            "identity": resolved_identity,
            "market": snapshot,
            "financial_package": {k: v for k, v in financial_package.items() if k != "fmp_statements"},
            "financial_data_quality": financial_package.get("financial_data_quality"),
            "research": {},
            "point_in_time": {"requested_as_of": as_of.isoformat(), "basis": "SEC facts filtered by filing acceptance date <= cutoff; market snapshot best-effort"},
            "limitations": ["lightweight point-in-time reconstruction: no valuation/forecast/dependency layers; market price best-effort"],
        }
    except Exception:  # pylint: disable=broad-except
        return None


def _resolve_cik_identity(ticker: str, http) -> dict | None:
    try:
        from invest.dependencies.cold_start import resolve_unseen_company

        identity = resolve_unseen_company(http, ticker)
        if identity.get("cik"):
            return {"ticker": ticker.upper(), "cik": str(identity["cik"]), "name": identity.get("name"), "is_foreign": bool(identity.get("foreign"))}
    except Exception:  # pylint: disable=broad-except
        return None
    return None


def _safe_market(ticker, http, identity, as_of):
    try:
        from invest.analysis.acquisition import _profile_snapshot

        return _profile_snapshot(ticker, http, identity, as_of)
    except Exception:  # pylint: disable=broad-except
        return None


def _load_cached_analysis(ticker: str, as_of: datetime) -> dict | None:
    path = ANALYSES_DIR / f"{ticker.lower()}.json"
    if not path.is_file():
        return None
    try:  # pragma: no cover - depends on cache contents
        data = json.loads(path.read_text(encoding="utf-8"))
        cached_as_of = data.get("as_of")
        if cached_as_of and _parse_cutoff(cached_as_of) <= as_of:
            return data
    except Exception:  # pylint: disable=broad-except
        return None
    return None


__all__ = ["analysis_at_cutoff"]
