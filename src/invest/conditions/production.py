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
from .sectors import SECTOR_OPERATING_SERIES, build_sector_conditions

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
# Sector operating indicators mapped to FRED series (see conditions.sectors).
_SECTOR_FRED_SERIES = tuple(dict.fromkeys(series_id for rows in SECTOR_OPERATING_SERIES.values() for series_id, *_rest in rows))
# All production FRED series fetched for one analytical cutoff (macro + sector operating indicators).
_PRODUCTION_FRED_SERIES = tuple(dict.fromkeys((*_CORE_FRED_SERIES, *_SECTOR_FRED_SERIES)))
# Sector proxy ETFs (SPDR + regional), fetched live for the sector price view.
_SECTOR_ETFS = ("SPY", "XLB", "XLC", "XLE", "XLF", "XLI", "XLK", "XLP", "XLRE", "XLU", "XLV", "XLY", "EZU", "EWJ", "MCHI", "EWT")


def _infer_interval_days(dates: list[str] | None) -> float | None:
    """Infer the observation cadence (days) from dated observations for freshness semantics."""
    parsed: list[datetime] = []
    for value in (dates or [])[-24:]:
        try:
            parsed.append(datetime.fromisoformat(str(value)[:10]).replace(tzinfo=UTC))
        except ValueError:
            continue
    if len(parsed) < 2:
        return None
    gaps = sorted((parsed[index] - parsed[index - 1]).days for index in range(1, len(parsed)) if (parsed[index] - parsed[index - 1]).days > 0)
    if not gaps:
        return None
    return float(gaps[len(gaps) // 2])


def _frequency_from_dates(dates: list[str] | None) -> str:
    interval = _infer_interval_days(dates)
    if interval is None:
        return "unknown"
    if interval <= 2:
        return "daily"
    if interval <= 10:
        return "weekly"
    if interval <= 45:
        return "monthly"
    return "quarterly"


def _freshness_status(latest_observation_date: str | None, as_of: datetime, *, interval_days: float | None = None) -> str:
    """Frequency-aware freshness relative to the analytical cutoff.

    Monthly observations carry first-of-month dates and publication lags, so a blanket 45-day
    threshold mislabels the latest available monthly print as stale. Daily/weekly series keep the
    original 45/120-day thresholds; lower-frequency series receive thresholds proportional to
    their cadence (monthly: fresh <= 75 days, stale <= 150 days).
    """
    if not latest_observation_date:
        return "unavailable"
    try:
        latest = datetime.fromisoformat(str(latest_observation_date)[:10]).replace(tzinfo=UTC)
    except ValueError:
        return "unknown"
    age_days = (as_of - latest).days
    cadence = float(interval_days) if isinstance(interval_days, (int, float)) and interval_days > 0 else 1.0
    fresh_limit = max(45.0, 2.0 * cadence + 15.0)
    stale_limit = max(120.0, 4.0 * cadence + 30.0)
    if age_days <= fresh_limit:
        return "fresh"
    if age_days <= stale_limit:
        return "stale"
    return "very_stale"


def build_live_fred_doc(http: CachedHttpClient, as_of: datetime, api_key: str | None, series_ids: tuple[str, ...] | None = None) -> dict:
    """Fetch FRED observations into the doc shape expected by ``build_regional_macro``."""
    client = FredClient(http, api_key)
    series: dict[str, dict] = {}
    missing: list[str] = []
    start = (as_of - timedelta(days=365 * 3)).date().isoformat()
    end = as_of.date().isoformat()
    for series_id in series_ids or _PRODUCTION_FRED_SERIES:
        try:
            # ALFRED point-in-time vintage: restrict observations to what was knowable at the cutoff.
            payload, _meta = client.observations(series_id, observation_start=start, observation_end=end, realtime_start=start, realtime_end=end)
        except ProviderError:
            missing.append(series_id)
            continue
        rows = [row for row in payload.get("observations", []) if str(row.get("date", "")) <= end]
        if not rows:
            missing.append(series_id)
            continue
        dates = [row["date"] for row in rows]
        series[series_id] = {
            "series_id": series_id,
            "dates": dates,
            "values": [row["value"] for row in rows],
            "frequency": _frequency_from_dates(dates),
            "last_updated": dates[-1],
            "vintage_end": end,
        }
    return {
        "snapshot_version": "production-live",
        "provider_metadata": {
            "source": "FRED/ALFRED",
            "retrieved_at": as_of.isoformat(),
            "vintage_end": end,
            "series_requested": list(series_ids or _PRODUCTION_FRED_SERIES),
        },
        "series": series,
        "missing_series": missing,
    }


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
    # Frequency-aware freshness per series (latest observation vs as_of).
    freshness = {}
    series_intervals = {}
    for series_id, doc in series.items():
        dates = doc.get("dates") or []
        interval = _infer_interval_days(dates)
        series_intervals[series_id] = interval
        freshness[series_id] = _freshness_status(dates[-1] if dates else None, as_of, interval_days=interval)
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
        "series_cadence_days": series_intervals,
        "freshness_policy": {
            "basis": "observation_date_vs_as_of",
            "daily_weekly": {"fresh_max_days": 45, "stale_max_days": 120},
            "monthly": {"fresh_max_days": 75, "stale_max_days": 150},
            "rule": "max(45, 2*cadence+15) fresh; max(120, 4*cadence+30) stale",
            "vintage_end": fred_doc.get("provider_metadata", {}).get("vintage_end"),
        },
        "stale_series": stale,
        "missing_series": fred_doc.get("missing_series", []),
        "event_duration": {},
        "structured_inputs": {"condition_ids": {series_id: series_id for series_id in series}},
        "note": "Live dated ALFRED/FRED and ETF observations at one cutoff; sector operating indicators from mapped FRED series; demonstration filing proxies (TSMC/Ferrari) excluded from production.",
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


def _minimal_sector_view(sector_fixture: dict, as_of: datetime) -> dict:  # pragma: no cover - fallback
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
