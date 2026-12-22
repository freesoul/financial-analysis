"""Market profile acquisition and FX/ADR/price/beta fallback helpers for generic analysis."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

from ..artifacts import iso_utc
from ..config import env
from ..data.http import CachedHttpClient
from ..data.providers import EodhdClient
from ..data.sec import SecEdgarClient
from ..errors import ProviderError, ValidationError
from ..valuation.data import fetch_market_snapshot


def _sector_from_sic(sic: str, description: str) -> str:  # pylint: disable=too-many-return-statements
    desc = str(description or "").lower()
    digits = str(sic or "").strip()[:2]
    if "pharmaceutical" in desc or "biological" in desc or (digits == "28" and "chemical" not in desc):
        return "Healthcare"
    if "semiconductor" in desc or digits in {"36", "7372"}:
        return "Technology"
    if "video" in desc or "motion picture" in desc or "broadcast" in desc or "communication" in desc:
        return "Communication Services"
    if "oil" in desc or "gas" in desc or "petroleum" in desc:
        return "Energy"
    if "bank" in desc or "insurance" in desc or "credit" in desc or "financial" in desc:
        return "Financial Services"
    if "special industry machinery" in desc or "industrial" in desc or "machinery" in desc:
        return " industrials".strip().title()
    if "business services" in desc:
        return "Technology"
    return "Industrials"


def _country_from_submissions(submissions: dict) -> str:
    addr = (submissions.get("addresses") or {}).get("business") or {}
    state = str(addr.get("stateOrCountry") or "").strip()
    desc = str(addr.get("stateOrCountryDescription") or "").strip()
    us_states = {
        "AL",
        "AK",
        "AZ",
        "AR",
        "CA",
        "CO",
        "CT",
        "DE",
        "FL",
        "GA",
        "HI",
        "ID",
        "IL",
        "IN",
        "IA",
        "KS",
        "KY",
        "LA",
        "ME",
        "MD",
        "MA",
        "MI",
        "MN",
        "MS",
        "MO",
        "MT",
        "NE",
        "NV",
        "NH",
        "NJ",
        "NM",
        "NY",
        "NC",
        "ND",
        "OH",
        "OK",
        "OR",
        "PA",
        "RI",
        "SC",
        "SD",
        "TN",
        "TX",
        "UT",
        "VT",
        "VA",
        "WA",
        "WV",
        "WI",
        "WY",
        "DC",
    }
    if state in us_states or state == "United States":
        return "United States"
    return desc or "United States"


def _blume_adjust_beta(raw_beta: float) -> float:
    """Apply standard Blume mean-reversion shrinkage (0.67 raw + 0.33 market beta 1.0)."""
    return 0.67 * float(raw_beta) + 0.33 * 1.0


def _eodhd_history_price_beta(ticker: str, http: CachedHttpClient, as_of: datetime) -> dict:
    """Free/paid EODHD fallback for listing price and beta when FMP profile is unavailable."""
    client = EodhdClient(http, env("EODHD_API_KEY"))
    symbol = f"{ticker.upper()}.US"
    to_date = as_of.date().isoformat()
    from_date = (as_of.date() - timedelta(days=14)).isoformat()
    price_result = client.eod(symbol, from_date, to_date, limit_rows=10)
    latest = price_result.get("latest") or {}
    price = float(latest.get("adjusted_close") or latest.get("close"))
    beta_result = {"beta": None, "source": "EODHD daily returns vs SPY", "window_days": None, "status": "not_computed"}
    try:
        hist_from = (as_of.date() - timedelta(days=370)).isoformat()
        stock = client.eod(symbol, hist_from, to_date, limit_rows=400)
        market = client.eod("SPY.US", hist_from, to_date, limit_rows=400)
        stock_map = {row["date"]: float(row.get("adjusted_close") or row.get("close")) for row in stock.get("rows", []) if row.get("date") and (row.get("adjusted_close") or row.get("close"))}
        market_map = {row["date"]: float(row.get("adjusted_close") or row.get("close")) for row in market.get("rows", []) if row.get("date") and (row.get("adjusted_close") or row.get("close"))}
        dates = sorted(set(stock_map) & set(market_map))
        if len(dates) >= 60:
            sr = [math.log(stock_map[dates[i]] / stock_map[dates[i - 1]]) for i in range(1, len(dates))]
            mr = [math.log(market_map[dates[i]] / market_map[dates[i - 1]]) for i in range(1, len(dates))]
            mean_s = sum(sr) / len(sr)
            mean_m = sum(mr) / len(mr)
            cov = sum((a - mean_s) * (b - mean_m) for a, b in zip(sr, mr, strict=True))
            var = sum((b - mean_m) ** 2 for b in mr)
            if var > 0:
                beta_result = {
                    "beta": cov / var,
                    "source": "EODHD daily returns vs SPY.US",
                    "window_days": len(dates),
                    "status": "computed_short_window_provider_limited",
                    "warning": "EODHD endpoint returned approximately one year of daily history under current plan; beta uses short-window OLS and is lower-confidence than a five-year monthly beta.",
                }
    except (ProviderError, ValidationError, ValueError, KeyError, OSError) as exc:
        beta_result["error"] = f"{type(exc).__name__}: {exc}"
    return {
        "price": price,
        "price_currency": "USD",
        "latest_date": latest.get("date"),
        "beta": beta_result.get("beta"),
        "beta_detail": beta_result,
        "source_url": price_result.get("source_url"),
        "retrieved_at": price_result.get("retrieved_at"),
        "sha256": price_result.get("sha256"),
    }


def _profile_snapshot(ticker: str, http: CachedHttpClient, identity: dict, as_of: datetime) -> dict:
    try:
        snapshot = fetch_market_snapshot(ticker, http=http)
        if snapshot.get("price") is None:
            raise ProviderError(f"FMP profile missing price for {ticker}")
        snapshot["price_currency"] = str(snapshot.get("price_currency") or "USD").upper()
        snapshot["currency"] = snapshot["price_currency"]
        snapshot["beta_detail"] = {"source": "FMP profile beta", "status": "provider_estimate"}
        snapshot["fmp_available"] = True
        return snapshot
    except (ProviderError, ValidationError, ValueError, KeyError, OSError) as exc:
        sec = SecEdgarClient(http)
        submissions, _ = sec.fetch_submissions(identity["cik"])
        eod = _eodhd_history_price_beta(ticker, http, as_of)
        sic = str(submissions.get("sic") or "")
        sic_desc = str(submissions.get("sicDescription") or "")
        return {
            "ticker": ticker.upper(),
            "company_name": submissions.get("name") or identity.get("name"),
            "price": eod["price"],
            "price_currency": eod["price_currency"],
            "market_cap": None,
            "market_cap_source": "to_be_computed_from_EODHD_price_and_SEC_shares_with_ADS_ratio",
            "cik": identity.get("cik"),
            "exchange": (submissions.get("exchanges") or [None])[0],
            "industry": sic_desc or "unknown",
            "sector": _sector_from_sic(sic, sic_desc),
            "country": _country_from_submissions(submissions),
            "description": f"SEC SIC {sic}: {sic_desc}",
            "employees": None,
            "beta": eod.get("beta"),
            "beta_detail": eod.get("beta_detail"),
            "currency": eod["price_currency"],
            "source_url": eod.get("source_url") or "",
            "retrieved_at": eod.get("retrieved_at") or iso_utc(datetime.now(UTC)),
            "sha256": eod.get("sha256"),
            "latest_market_date": eod.get("latest_date"),
            "provider": "SEC EDGAR submissions + EODHD EOD fallback",
            "fmp_available": False,
            "fmp_fallback_reason": f"{type(exc).__name__}: {str(exc)[:180]}",
        }
