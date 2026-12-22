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


def _yahoo_monthly_series(ticker: str, http: CachedHttpClient, as_of: datetime, lookback_years: int) -> dict:
    """Fetch month-end adjusted closes from Yahoo's public chart endpoint for beta estimation."""
    import json as _json  # pylint: disable=import-outside-toplevel
    import urllib.parse  # pylint: disable=import-outside-toplevel

    symbol = urllib.parse.quote(str(ticker).upper())
    period2 = int(as_of.timestamp())
    period1 = int((as_of - timedelta(days=int(365.25 * lookback_years))).timestamp())
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?period1={period1}&period2={period2}&interval=1mo&events=div%2Csplit"
    try:
        response = http.get(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
        if response.status != 200:
            raise ProviderError(f"Yahoo chart HTTP {response.status} for {ticker}")
        payload = _json.loads(response.text())
        result = ((payload.get("chart") or {}).get("result") or [None])[0]
        if not result:
            raise ProviderError(f"Yahoo chart returned no result for {ticker}")
        timestamps = result.get("timestamp") or []
        closes = (((result.get("indicators") or {}).get("adjclose") or [{}])[0]).get("adjclose") or []
        prices = {}
        for ts, close in zip(timestamps, closes, strict=False):
            if close is None or close <= 0:
                continue
            month = datetime.fromtimestamp(float(ts), tz=UTC).strftime("%Y-%m")
            prices[month] = float(close)
        if len(prices) < 24:
            raise ProviderError(f"Yahoo chart returned only {len(prices)} monthly observations for {ticker}")
        return {
            "status": "ok",
            "ticker": str(ticker).upper(),
            "currency": ((result.get("meta") or {}).get("currency")),
            "prices": prices,
            "observations": len(prices),
            "source_url": response.url,
            "retrieved_at": response.retrieved_at.isoformat().replace("+00:00", "Z"),
            "sha256": response.sha256,
        }
    except (ProviderError, ValidationError, ValueError, KeyError, OSError) as exc:
        return {"status": "error", "ticker": str(ticker).upper(), "error": f"{type(exc).__name__}: {exc}", "prices": {}}


def _monthly_beta_from_series(stock_prices: dict, market_prices: dict, *, min_observations: int = 24, months: int | None = None) -> dict:
    """Compute OLS beta/correlation/R2 from aligned monthly log returns."""
    if not stock_prices or not market_prices:
        return {"status": "error", "error": "missing monthly price series"}
    dates = sorted(set(stock_prices) & set(market_prices))
    if months is not None:
        dates = dates[-months - 1 :]
    if len(dates) < min_observations + 1:
        return {"status": "error", "error": f"insufficient aligned monthly observations: {len(dates)}"}
    stock_returns = [math.log(stock_prices[dates[i]] / stock_prices[dates[i - 1]]) for i in range(1, len(dates))]
    market_returns = [math.log(market_prices[dates[i]] / market_prices[dates[i - 1]]) for i in range(1, len(dates))]
    mean_stock = sum(stock_returns) / len(stock_returns)
    mean_market = sum(market_returns) / len(market_returns)
    cov = sum((a - mean_stock) * (b - mean_market) for a, b in zip(stock_returns, market_returns, strict=True))
    var_market = sum((b - mean_market) ** 2 for b in market_returns)
    var_stock = sum((a - mean_stock) ** 2 for a in stock_returns)
    if var_market <= 0 or var_stock <= 0:
        return {"status": "error", "error": "zero return variance"}
    beta = cov / var_market
    correlation = cov / math.sqrt(var_stock * var_market)
    r_squared = correlation**2
    n_obs = len(stock_returns)
    standard_error = math.sqrt((1.0 - r_squared) * var_stock / ((n_obs - 2) * var_market)) if n_obs > 2 else None
    return {
        "status": "ok",
        "beta": beta,
        "correlation": correlation,
        "r_squared": r_squared,
        "standard_error": standard_error,
        "observations": n_obs,
        "return_months": len(dates),
        "window_start": dates[0],
        "window_end": dates[-1],
    }


def _eodhd_daily_beta_windows(ticker: str, http: CachedHttpClient, as_of: datetime) -> dict:
    """Compute multiple short daily windows from the provider-limited EODHD history."""
    try:
        client = EodhdClient(http, env("EODHD_API_KEY"))
        to_date = as_of.date().isoformat()
        hist_from = (as_of.date() - timedelta(days=370)).isoformat()
        stock = client.eod(f"{ticker.upper()}.US", hist_from, to_date, limit_rows=400)
        market = client.eod("SPY.US", hist_from, to_date, limit_rows=400)
        stock_map = {row["date"]: float(row.get("adjusted_close") or row.get("close")) for row in stock.get("rows", []) if row.get("date") and (row.get("adjusted_close") or row.get("close"))}
        market_map = {row["date"]: float(row.get("adjusted_close") or row.get("close")) for row in market.get("rows", []) if row.get("date") and (row.get("adjusted_close") or row.get("close"))}
        dates = sorted(set(stock_map) & set(market_map))
        windows = {}
        for window in (63, 126, 251):
            if len(dates) < window + 1:
                continue
            selected = dates[-(window + 1) :]
            sr = [math.log(stock_map[selected[i]] / stock_map[selected[i - 1]]) for i in range(1, len(selected))]
            mr = [math.log(market_map[selected[i]] / market_map[selected[i - 1]]) for i in range(1, len(selected))]
            mean_s = sum(sr) / len(sr)
            mean_m = sum(mr) / len(mr)
            cov = sum((a - mean_s) * (b - mean_m) for a, b in zip(sr, mr, strict=True))
            var = sum((b - mean_m) ** 2 for b in mr)
            if var > 0:
                correlation = cov / math.sqrt(sum((a - mean_s) ** 2 for a in sr) * var) if sum((a - mean_s) ** 2 for a in sr) > 0 else 0.0
                windows[f"daily_{window}d"] = {
                    "status": "ok",
                    "beta": cov / var,
                    "correlation": correlation,
                    "r_squared": correlation**2,
                    "observations": window,
                    "window_start": selected[0],
                    "window_end": selected[-1],
                }
        return {
            "status": "ok" if windows else "error",
            "windows": windows,
            "source": "EODHD daily adjusted close vs SPY.US",
            "provider_limitation": "Current plan returns approximately one year of daily history; daily windows are short-window and lower-confidence than monthly multi-year beta.",
        }
    except (ProviderError, ValidationError, ValueError, KeyError, OSError) as exc:
        return {"status": "error", "error": f"{type(exc).__name__}: {exc}", "windows": {}}


def _beta_reliability(candidate: dict) -> tuple[str, float]:
    corr = abs(float(candidate.get("correlation") or 0.0))
    obs = int(candidate.get("observations") or 0)
    beta = candidate.get("beta")
    if beta is None:
        return "unavailable", 0.0
    beta = float(beta)
    if beta < 0 or obs < 36 or corr < 0.10:
        return "unreliable", 0.15
    if obs >= 48 and corr >= 0.35:
        return "high", 0.85
    if obs >= 36 and corr >= 0.20:
        return "medium", 0.65
    return "low", 0.35


def estimate_robust_beta(  # pylint: disable=too-many-branches,too-many-statements,too-many-locals
    ticker: str,
    *,
    peers: dict | None = None,
    http: CachedHttpClient,
    as_of: datetime,
    market: dict | None = None,
    max_peers: int = 8,
) -> dict:
    """Estimate beta with multi-window regression, peer betas, reliability shrinkage and ranges.

    Own stock beta is never arbitrarily clamped. Noisy, negative or low-correlation short-window
    estimates trigger explicit reliability flags and reliability-weighted shrinkage toward peer
    or market beta; all raw candidates and the resulting uncertainty range remain visible.
    """
    market = market or {}
    spy = _yahoo_monthly_series("SPY", http, as_of, 5)
    own_series = _yahoo_monthly_series(ticker, http, as_of, 5)
    candidates = []
    if own_series.get("status") == "ok" and spy.get("status") == "ok":
        for years, suffix, min_obs in ((5, "monthly_5y", 36), (3, "monthly_3y", 24)):
            stats = _monthly_beta_from_series(own_series["prices"], spy["prices"], min_observations=min_obs, months=years * 12)
            if stats.get("status") == "ok":
                cand = {
                    "name": suffix,
                    "source": "Yahoo Finance monthly adjusted close vs SPY",
                    "window_years": years,
                    **stats,
                }
                cand["reliability"], cand["reliability_weight"] = _beta_reliability(cand)
                candidates.append(cand)
    eodhd_windows = _eodhd_daily_beta_windows(ticker, http, as_of)
    for name, stats in (eodhd_windows.get("windows") or {}).items():
        cand = {
            "name": name,
            "source": eodhd_windows.get("source"),
            "window": name,
            **stats,
            "reliability": "low",
            "reliability_weight": 0.35,
            "note": "short daily window provider-limited to ~1 year",
        }
        candidates.append(cand)
    if market.get("beta") is not None:
        provider_beta = float(market["beta"])
        provider_detail = market.get("beta_detail") or {}
        candidates.append(
            {
                "name": "provider_estimate",
                "source": provider_detail.get("source") or "provider profile beta",
                "beta": provider_beta,
                "observations": None,
                "correlation": None,
                "r_squared": None,
                "reliability": "medium" if provider_detail.get("status") == "provider_estimate" else "low",
                "reliability_weight": 0.55 if provider_detail.get("status") == "provider_estimate" else 0.35,
                "provider_status": provider_detail.get("status"),
            }
        )
    peer_rows = []
    peer_betas = []
    seen_peers = set()
    for peer_ticker, row in sorted((peers or {}).get("peer_metrics", {}).items()):
        if not row.get("included") or peer_ticker in seen_peers:
            continue
        if len(peer_rows) >= max_peers:
            break
        seen_peers.add(peer_ticker)
        peer_series = _yahoo_monthly_series(peer_ticker, http, as_of, 5)
        peer_stats = _monthly_beta_from_series(peer_series.get("prices") or {}, spy.get("prices") or {}, min_observations=36, months=60)
        peer_row = {
            "peer": peer_ticker,
            "beta": peer_stats.get("beta") if peer_stats.get("status") == "ok" else None,
            "correlation": peer_stats.get("correlation") if peer_stats.get("status") == "ok" else None,
            "observations": peer_stats.get("observations") if peer_stats.get("status") == "ok" else peer_series.get("observations"),
            "window": "monthly_5y",
            "source": "Yahoo Finance monthly adjusted close vs SPY",
            "status": peer_stats.get("status"),
            "error": peer_series.get("error") or peer_stats.get("error"),
        }
        peer_rows.append(peer_row)
        if peer_row["beta"] is not None:
            peer_betas.append(float(peer_row["beta"]))
    peer_betas_sorted = sorted(peer_betas)
    peer_median = None
    if peer_betas_sorted:
        n = len(peer_betas_sorted)
        peer_median = peer_betas_sorted[n // 2] if n % 2 else (peer_betas_sorted[n // 2 - 1] + peer_betas_sorted[n // 2]) / 2.0
    own_candidates = [c for c in candidates if c.get("name", "").startswith("monthly_")]
    primary = None
    for preferred in ("monthly_5y", "monthly_3y"):
        primary = next((c for c in own_candidates if c.get("name") == preferred), None)
        if primary is not None:
            break
    raw_beta = float(primary["beta"]) if primary else None
    reliability = primary.get("reliability") if primary else "unavailable"
    weight = float(primary.get("reliability_weight", 0.0)) if primary else 0.0
    anchor_name = "none"
    anchor_beta = None
    if len(peer_betas) >= 3 and peer_median is not None:
        anchor_name = "peer_median_5y"
        anchor_beta = peer_median
    elif peer_median is not None:
        anchor_name = "peer_median_small_sample"
        anchor_beta = peer_median
    else:
        anchor_name = "market_beta_1.0"
        anchor_beta = 1.0
    selected_own = raw_beta
    selection_basis = ""
    warnings = []
    if raw_beta is None:
        selected_own = anchor_beta
        reliability = "fallback_no_company_monthly_beta"
        selection_basis = f"no usable company monthly regression; beta fallback to {anchor_name}"
        warnings.append("company_monthly_beta_unavailable:fallback_to_peer_or_market_beta")
    elif reliability in {"low", "unreliable"}:
        shrink_weight = 0.35 if reliability == "low" else 0.15
        selected_own = shrink_weight * raw_beta + (1.0 - shrink_weight) * anchor_beta
        selection_basis = (
            f"reliability-weighted shrinkage: {shrink_weight:.0%} raw beta {raw_beta:.4f} + {1.0 - shrink_weight:.0%} {anchor_name} {anchor_beta:.4f}; "
            f"company beta reliability={reliability}, correlation={primary.get('correlation')}, observations={primary.get('observations')}"
        )
        warnings.append(f"beta_reliability_{reliability}:raw_company_beta_{raw_beta:.4f}_shrunk_to_{selected_own:.4f}_toward_{anchor_name}")
        if raw_beta < 0:
            warnings.append("negative_company_beta_outlier_not_used_as_sustainable_business_risk_estimate")
    else:
        # Even a usable beta receives modest mean-reversion/peer anchoring; stronger when peers exist.
        shrink_weight = weight
        selected_own = shrink_weight * raw_beta + (1.0 - shrink_weight) * anchor_beta
        selection_basis = (
            f"reliability-weighted beta: {shrink_weight:.0%} raw beta {raw_beta:.4f} + {1.0 - shrink_weight:.0%} {anchor_name} {anchor_beta:.4f}; "
            f"company beta reliability={reliability}, correlation={primary.get('correlation')}, observations={primary.get('observations')}"
        )
    if len(peer_betas) < 3:
        warnings.append(f"peer_beta_sample_small_or_unavailable:n={len(peer_betas)}")
    range_values = []
    for cand in candidates:
        if cand.get("beta") is not None and cand.get("name", "").startswith("monthly_"):
            range_values.append(float(cand["beta"]))
    range_values.extend(peer_betas)
    if len(range_values) < 2:
        range_low = selected_own - 0.25
        range_high = selected_own + 0.25
        range_basis = "explicit_uncertainty_band_insufficient_multi_source_candidates"
    else:
        range_low = min(range_values)
        range_high = max(range_values)
        range_basis = "min/max across available monthly company windows and peer 5y betas; includes raw negative/noisy observations if present and is not clamped"
    return {
        "ticker": str(ticker).upper(),
        "selected_own_beta": selected_own,
        "raw_company_beta": raw_beta,
        "company_beta_detail": {
            "source": primary.get("source") if primary else "peer/market fallback",
            "status": reliability,
            "beta": selected_own,
            "raw_beta": raw_beta,
            "window": primary.get("name") if primary else "fallback",
            "window_start": primary.get("window_start") if primary else None,
            "window_end": primary.get("window_end") if primary else None,
            "observations": primary.get("observations") if primary else None,
            "correlation": primary.get("correlation") if primary else None,
            "r_squared": primary.get("r_squared") if primary else None,
            "standard_error": primary.get("standard_error") if primary else None,
            "selection_basis": selection_basis,
            "reliability": reliability,
            "uncertainty_range": {"low": range_low, "base": selected_own, "high": range_high, "basis": range_basis},
            "candidates": candidates,
            "peer_betas": peer_rows,
            "peer_beta_median": peer_median,
            "anchor": {"name": anchor_name, "beta": anchor_beta},
            "warnings": warnings,
        },
        "peer_betas": peer_rows,
        "candidates": candidates,
        "reliability": reliability,
        "warnings": warnings,
        "selection_basis": selection_basis,
        "uncertainty_range": {"low": range_low, "base": selected_own, "high": range_high, "basis": range_basis},
    }
