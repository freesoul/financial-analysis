"""Production shared-conditions acquisition for the unified analysis pipeline.

The generic ``invest analyze`` path historically reused the Milestone-3 *case* conditions report
(``cases.conditions_case.build_conditions_case_report``), which loads fixed FRED/ECB/Treasury/VIX
fixtures and Ferrari/TSMC demonstration filings. That is acceptable for offline replay and case tests
but wrong for production: a production analysis of any company would present stale/demo macro data as
if current.

This module builds conditions from **live, dated observations** using the existing provider clients and
the existing deterministic builders (``conditions.macro.build_regional_macro`` and
``conditions.sectors.build_sector_conditions``), preserving vintage/freshness semantics and clearly
distinguishing unavailable conditions from neutral ones. When live acquisition fails it returns an
explicit ``unavailable`` payload; it never silently substitutes demonstration fixtures.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from ..data.fred import FredClient
from ..data.http import CachedHttpClient
from ..data.policies import get_policy
from ..errors import ProviderError
from .macro import build_regional_macro
from .sectors import build_sector_conditions

# Core macro/rates/credit/FX series used by the regional panels and dependency research.
_CORE_FRED_SERIES = (
    "CPIAUCSL",
    "CPILFESL",
    "PAYEMS",
    "UNRATE",
    "INDPRO",
    "PCEC96",
    "UMCSENT",
    "RSAFS",
    "T10Y2Y",
    "T10Y3M",
    "DFII10",
    "BAMLH0A0HYM2",
    "NFCI",
    "DCOILWTICO",
    "DEXUSEU",
    "DEXJPUS",
    "DEXCHUS",
    "MORTGAGE30US",
)
# Sector proxy ETFs (SPDR + regional), fetched live for the sector price view.
_SECTOR_ETFS = ("SPY", "XLB", "XLC", "XLE", "XLF", "XLI", "XLK", "XLP", "XLRE", "XLU", "XLV", "XLY", "EZU", "EWJ", "MCHI", "EWT")


def _freshness_status(latest_observation_date: str | None, as_of: datetime) -> str:
    if not latest_observation_date:
        return "unavailable"
    try:
        latest = datetime.fromisoformat(str(latest_observation_date)[:10]).replace(tzinfo=UTC)
    except ValueError:
        return "unknown"
    age_days = (as_of - latest).days
    if age_days <= 45:
        return "fresh"
    if age_days <= 120:
        return "stale"
    return "very_stale"


def build_live_fred_doc(http: CachedHttpClient, as_of: datetime, api_key: str | None, series_ids: tuple[str, ...] | None = None) -> dict:
    """Fetch FRED observations into the doc shape expected by ``build_regional_macro``."""
    client = FredClient(http, api_key)
    series: dict[str, dict] = {}
    missing: list[str] = []
    start = (as_of - timedelta(days=365 * 3)).date().isoformat()
    end = as_of.date().isoformat()
    for series_id in series_ids or _CORE_FRED_SERIES:
        try:
            payload, _meta = client.observations(series_id, observation_start=start, observation_end=end)
        except ProviderError:
            missing.append(series_id)
            continue
        rows = [row for row in payload.get("observations", []) if str(row.get("date", "")) <= end]
        if not rows:
            missing.append(series_id)
            continue
        series[series_id] = {
            "series_id": series_id,
            "dates": [row["date"] for row in rows],
            "values": [row["value"] for row in rows],
            "last_updated": rows[-1]["date"],
        }
    return {"snapshot_version": "production-live", "provider_metadata": {"source": "FRED", "retrieved_at": as_of.isoformat()}, "series": series, "missing_series": missing}


def build_live_sector_fixture(http: CachedHttpClient, as_of: datetime) -> dict:
    """Fetch SPY + sector/regional ETF daily adjusted closes for the sector price view."""
    from ..analysis.market_data import fetch_daily_history  # local import to avoid cycle

    prices: dict[str, list[dict]] = {}
    for etf in _SECTOR_ETFS:
        try:
            history = fetch_daily_history(etf, http=http, as_of=as_of, lookback_days=400)
        except ProviderError:
            continue
        if history.get("status") != "ok":
            continue
        prices[f"{etf}.US"] = [{"date": day, "adjusted_close": close, "close": close} for day, close in sorted(history["closes"].items())]
    return {"snapshot_version": "production-live", "provider_metadata": {"source": "market-data router", "retrieved_at": as_of.isoformat()}, "prices": prices}


def build_production_conditions(
    http: CachedHttpClient,
    as_of: datetime,
    *,
    api_key: str | None,
    market: dict | None = None,
    sector_fixture: dict | None = None,
    fred_doc: dict | None = None,
) -> dict:
    """Build a production conditions report from live dated data, labeling source and freshness.

    Returns a report with ``source="production_live"`` and per-series freshness. If core macro cannot
    be acquired, returns ``status="unavailable"`` with reasons — never a silently-substituted fixture.
    """
    if as_of.tzinfo is None:
        as_of = as_of.replace(tzinfo=UTC)
    fred_doc = fred_doc or build_live_fred_doc(http, as_of, api_key)
    sector_fixture = sector_fixture or build_live_sector_fixture(http, as_of)
    series = fred_doc.get("series") or {}
    if not series:
        reason = "FRED API key unavailable or no live macro series could be acquired"
        if not api_key:
            reason = "FRED_API_KEY not configured; live macro conditions unavailable"
        return {
            "status": "unavailable",
            "source": "production_live",
            "as_of": as_of.isoformat(),
            "reason": reason,
            "missing_series": fred_doc.get("missing_series", []),
            "note": "Macro/sector conditions are unavailable rather than neutral; dependency and valuation analysis must treat them as unknown, not zero.",
        }
    # Freshness per series (latest observation vs as_of).
    freshness = {}
    for series_id, doc in series.items():
        dates = doc.get("dates") or []
        freshness[series_id] = _freshness_status(dates[-1] if dates else None, as_of)
    macro = _safe_regional_macro(fred_doc, as_of)
    # Sector view built from live ETF prices; M3 demo filings (TSMC MOPS / Ferrari ESEF) intentionally omitted.
    try:
        sectors = build_sector_conditions(sector_fixture, fred_doc, {}, {}, as_of)
    except (ProviderError, ValueError, KeyError, TypeError):
        sectors = _minimal_sector_view(sector_fixture, as_of)
    try:
        from .volatility import build_regional_market_risk  # local import to avoid heavy import at module load

        regional_market_risk = (build_regional_market_risk(sector_fixture, fred_doc, as_of) or {}).get("regions", {})
    except (ProviderError, ValueError, KeyError):
        regional_market_risk = {}
    regional_conditions = {}
    for region_key, region_macro in macro.items():
        if region_key in {"as_of", "builder"}:
            continue
        regional_conditions[region_key] = {
            "macro": region_macro,
            "market_risk": regional_market_risk.get(region_key) or regional_market_risk.get(region_key.replace("united_states", "us")),
        }
    stale = sorted(series_id for series_id, state in freshness.items() if state in {"stale", "very_stale"})
    return {
        "status": "ok" if not stale else "ok_with_stale",
        "source": "production_live",
        "as_of": as_of.isoformat(),
        "regional_conditions": regional_conditions,
        "sector_conditions": sectors,
        "series_freshness": freshness,
        "stale_series": stale,
        "missing_series": fred_doc.get("missing_series", []),
        "event_duration": {},
        "structured_inputs": {"condition_ids": {series_id: series_id for series_id in series}},
        "note": "Live dated FRED/ETF observations; demonstration filing proxies (TSMC/Ferrari) excluded from production.",
    }


def _safe_regional_macro(fred_doc: dict, as_of: datetime) -> dict:
    """Rich regional macro from the M3 builder when its ECB/World Bank companions are available,
    otherwise a robust FRED-only regional summary. Never raises on missing companions."""
    try:
        full = build_regional_macro(fred_doc, _empty_ecb(), _empty_worldbank(), _empty_treasury(), as_of)
        if isinstance(full, dict) and full.get("us"):
            return full
    except (ProviderError, ValueError, KeyError, TypeError):
        pass
    return _minimal_regional_macro(fred_doc, as_of)


def _series_yoy(series: dict, as_of: datetime) -> dict | None:
    dates = series.get("dates") or []
    values = series.get("values") or []
    rows = [(d, v) for d, v in zip(dates, values, strict=False) if str(d)[:10] <= as_of.date().isoformat()]
    if len(rows) < 13:
        return None
    latest_d, latest_v = rows[-1]
    prior_v = rows[-13][1]
    yoy = (latest_v / prior_v - 1.0) if prior_v else None
    return {"value": latest_v, "date": latest_d, "yoy": yoy}


def _series_level(series: dict, as_of: datetime) -> dict | None:
    dates = series.get("dates") or []
    values = series.get("values") or []
    rows = [(d, v) for d, v in zip(dates, values, strict=False) if str(d)[:10] <= as_of.date().isoformat()]
    if not rows:
        return None
    latest_d, latest_v = rows[-1]
    return {"value": latest_v, "date": latest_d}


def _minimal_regional_macro(fred_doc: dict, as_of: datetime) -> dict:
    """FRED-only regional summary used when M3's fuller builder needs unavailable companions."""
    series = fred_doc.get("series") or {}

    def _get(series_id):
        doc = series.get(series_id)
        return doc or None

    us = {
        "headline_cpi_yoy": _series_yoy(_get("CPIAUCSL"), as_of) if _get("CPIAUCSL") else None,
        "core_cpi_yoy": _series_yoy(_get("CPILFESL"), as_of) if _get("CPILFESL") else None,
        "unemployment_rate": _series_level(_get("UNRATE"), as_of) if _get("UNRATE") else None,
        "industrial_production_yoy": _series_yoy(_get("INDPRO"), as_of) if _get("INDPRO") else None,
        "consumer_sentiment": _series_level(_get("UMCSENT"), as_of) if _get("UMCSENT") else None,
    }
    global_macro = {
        "curve_10y_2y": _series_level(_get("T10Y2Y"), as_of) if _get("T10Y2Y") else None,
        "real_yield_10y": _series_level(_get("DFII10"), as_of) if _get("DFII10") else None,
        "hy_credit_spread": _series_level(_get("BAMLH0A0HYM2"), as_of) if _get("BAMLH0A0HYM2") else None,
        "financial_conditions": _series_level(_get("NFCI"), as_of) if _get("NFCI") else None,
        "brent_oil": _series_level(_get("DCOILWTICO"), as_of) if _get("DCOILWTICO") else None,
    }
    return {"as_of": as_of.date().isoformat(), "us": us, "europe": {}, "asia": {}, "global": global_macro, "builder": "fred_only_fallback"}


def _minimal_sector_view(sector_fixture: dict, as_of: datetime) -> dict:
    """Live sector price summary when the full sector builder lacks required inputs."""
    from .model import trailing_return

    prices = (sector_fixture or {}).get("prices", {})
    spy = [row for row in prices.get("SPY.US", []) if str(row.get("date"))[:10] <= as_of.date().isoformat()]
    spy_closes = [float(r.get("adjusted_close") or r.get("close")) for r in spy if (r.get("adjusted_close") or r.get("close"))]
    return {
        "as_of": as_of.isoformat(),
        "sectors": [],
        "benchmark": {"symbol": "SPY.US", "returns": {"1m": trailing_return(spy_closes, 21), "3m": trailing_return(spy_closes, 63), "12m": trailing_return(spy_closes, 250)}},
        "builder": "minimal_live_sector_view",
        "note": "Sector operating/filing proxies unavailable live; sector price view only.",
    }


def _empty_ecb() -> dict:
    return {"snapshot_version": "production-live", "series": {}}


def _empty_worldbank() -> dict:
    return {"snapshot_version": "production-live", "panels": {}}


def _empty_treasury() -> dict:
    return {"snapshot_version": "production-live", "yields": {}}


__all__ = ["build_live_fred_doc", "build_live_sector_fixture", "build_production_conditions", "get_policy"]
