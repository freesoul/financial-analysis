"""Market profile acquisition and FX/ADR/price/beta fallback helpers for generic analysis."""

from __future__ import annotations

import math
import re
from datetime import UTC, datetime

from ..artifacts import iso_utc
from ..data.http import CachedHttpClient
from ..data.sec import SecEdgarClient
from ..errors import ProviderError, ValidationError
from .benchmarks import BENCHMARKS, resolve_benchmark, translate_beta_prices, venue_symbol
from .market_data import beta_from_daily_closes, fetch_daily_history, fetch_listing_price, fetch_month_end_series


def _sector_from_sic(sic: str, description: str) -> str:  # pylint: disable=too-many-return-statements
    """Map SEC SIC code/description to the analysis sector taxonomy.

    Uses the complete SIC code where a division (two digits) is too coarse (e.g. 7372
    Prepackaged Software belongs to Technology, not the broad Business Services division).
    """
    desc = str(description or "").lower()
    code = re.sub(r"\D", "", str(sic or ""))
    division = code[:2]
    if "pharmaceutical" in desc or "biological" in desc or (division == "28" and "chemical" not in desc):
        return "Healthcare"
    if (
        "semiconductor" in desc
        or "software" in desc
        or "computer" in desc
        or "data processing" in desc
        or "internet" in desc
        or "technology" in desc
        or "electronic" in desc
        or code in {"7372", "7370", "7371", "7373", "7374", "7377", "7378", "7379"}
        or division in {"36", "73"}
    ):
        return "Technology"
    if "video" in desc or "motion picture" in desc or "broadcast" in desc or "communication" in desc:
        return "Communication Services"
    if "oil" in desc or "gas" in desc or "petroleum" in desc:
        return "Energy"
    if "bank" in desc or "insurance" in desc or "credit" in desc or "financial" in desc:
        return "Financial Services"
    if "special industry machinery" in desc or "industrial" in desc or "machinery" in desc:
        return "Industrials"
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


def _short_window_beta(ticker: str, http: CachedHttpClient, as_of: datetime, *, benchmark: str | None = None, trading_currency=None, return_currency=None, fx_series=None) -> dict:
    """Best-effort short-window beta from any daily price source (Yahoo, then EODHD).

    Never fatal: an unavailable history is reported as ``not_computed`` with a diagnostic so the
    pipeline can continue with monthly beta or a disclosed fallback. Benchmark is resolved by the
    caller; stock and benchmark series are FX-translated before regression when currencies differ.
    """
    beta_result = {"beta": None, "source": None, "window_days": None, "status": "not_computed"}
    benchmark = benchmark or "SPY"
    benchmark_currency = BENCHMARKS.get(benchmark, (None, benchmark))[0]
    try:
        stock = fetch_daily_history(ticker, http=http, as_of=as_of, lookback_days=370)
        market = fetch_daily_history(benchmark, http=http, as_of=as_of, lookback_days=370)
    except (ProviderError, ValidationError, ValueError, KeyError, OSError) as exc:
        beta_result["error"] = f"{type(exc).__name__}: {exc}"
        return beta_result
    if stock.get("status") != "ok" or market.get("status") != "ok":
        beta_result["error"] = stock.get("error") or market.get("error") or "daily history unavailable"
        return beta_result
    stock_map, market_map, _fx_warn = translate_beta_prices(
        stock["closes"],
        market["closes"],
        stock_currency=stock.get("currency") or trading_currency,
        benchmark_currency=market.get("currency") or benchmark_currency,
        return_currency=return_currency or trading_currency,
        fx_series=fx_series,
    )
    if not stock_map or not market_map:
        beta_result["error"] = "mixed-currency short-window beta suppressed (FX unavailable)"
        return beta_result
    stats = beta_from_daily_closes(stock_map, market_map)
    if stats.get("status") != "ok":
        beta_result["error"] = stats.get("error")
        return beta_result
    provider = stock.get("provider") or "provider"
    beta_result.update(
        {
            "beta": stats["beta"],
            "source": f"{provider} daily returns vs {benchmark}",
            "window_days": stats.get("window_days"),
            "status": "computed_short_window_provider_limited",
            "correlation": stats.get("correlation"),
            "observations": stats.get("observations"),
            "warning": "Daily-history beta is a short-window OLS estimate and is lower-confidence than a five-year monthly beta.",
        }
    )
    return beta_result


def _profile_snapshot(ticker: str, http: CachedHttpClient, identity: dict, as_of: datetime, exchange: str | None = None) -> dict:
    """Resolve listing price, market cap and beta through every configured market-data provider.

    The profile never raises on a missing market price: it records per-provider attempts and a
    failure reason, so independent statement/fundamental research can still proceed and the
    valuation step can explicitly refuse what needs a price.
    """
    routed = fetch_listing_price(ticker, http=http, as_of=as_of, exchange=exchange, prefer_fmp_profile=True)
    sec = SecEdgarClient(http)
    submissions, _ = sec.fetch_submissions(identity["cik"])
    sic = str(submissions.get("sic") or "")
    sic_desc = str(submissions.get("sicDescription") or "")
    profile_extra = routed.get("profile") or {}
    base = {
        "ticker": ticker.upper(),
        "company_name": profile_extra.get("company_name") or submissions.get("name") or identity.get("name"),
        "price": routed.get("price"),
        "price_currency": str(routed.get("currency") or "USD").upper() if routed.get("price") is not None else None,
        "market_cap": routed.get("market_cap"),
        "market_cap_source": "provider_profile_market_cap" if routed.get("market_cap") is not None else None,
        "cik": identity.get("cik"),
        "exchange": profile_extra.get("exchange") or (submissions.get("exchanges") or [None])[0] or exchange,
        "industry": profile_extra.get("industry") or sic_desc or "unknown",
        "sector": profile_extra.get("sector") or _sector_from_sic(sic, sic_desc),
        "country": profile_extra.get("country") or _country_from_submissions(submissions),
        "description": profile_extra.get("description") or f"SEC SIC {sic}: {sic_desc}",
        "employees": profile_extra.get("employees"),
        "beta": routed.get("beta"),
        "beta_detail": {"source": "provider profile beta", "status": "provider_estimate"} if routed.get("beta") is not None else {"status": "unavailable"},
        "currency": str(routed.get("currency") or "USD").upper(),
        "source_url": routed.get("source_url") or "",
        "retrieved_at": routed.get("retrieved_at") or iso_utc(datetime.now(UTC)),
        "sha256": routed.get("sha256"),
        "latest_market_date": routed.get("latest_date"),
        "provider": f"{routed.get('provider') or 'SEC EDGAR'} market data" if routed.get("price") is not None else "SEC EDGAR submissions",
        "fmp_available": routed.get("provider") == "fmp",
        "market_data_provider": routed.get("provider"),
        "market_data_attempts": routed.get("attempts"),
        "market_data_diagnostics": routed.get("diagnostics"),
        "market_data_fallback_used": routed.get("fallback_used"),
        "quote_state": routed.get("quote_state"),
        "price_recency": routed.get("recency"),
    }
    if routed.get("price") is None:
        base["price_currency"] = str(reporting_guess(profile_extra, base)).upper()
        base["price_unavailable_reason"] = "; ".join(routed.get("diagnostics") or ["no provider returned a price"])
        base["quote_state"] = "unavailable"
    elif routed.get("provider") != "fmp":
        base["market_cap_source"] = base["market_cap_source"] or "to_be_computed_from_price_and_SEC_shares_with_ADS_ratio"
        base["fmp_fallback_reason"] = "FMP profile unavailable; listing price routed through fallback market-data providers"
    if routed.get("price") is None or routed.get("beta") is None:
        beta = _short_window_beta(ticker, http, as_of)
        if base.get("beta") is None and beta.get("beta") is not None:
            base["beta"] = beta["beta"]
            base["beta_detail"] = beta
        elif base.get("beta") is not None:
            base["short_window_beta_detail"] = beta
        else:
            base["beta_detail"] = beta
    return base


def reporting_guess(profile_extra: dict, base: dict) -> str:
    """Best guess of listing currency when no price provider supplied one."""
    return str(profile_extra.get("currency") or (base.get("currency") if base.get("currency") not in (None, "NONE") else "USD") or "USD")


def _yahoo_monthly_series(ticker: str, http: CachedHttpClient, as_of: datetime, lookback_years: int, exchange: str | None = None) -> dict:
    """Fetch month-end adjusted closes through the shared provider router (Yahoo then EODHD)."""
    series = fetch_month_end_series(ticker, http=http, as_of=as_of, lookback_years=lookback_years, exchange=exchange)
    if series.get("status") != "ok":
        return {"status": "error", "ticker": str(ticker).upper(), "error": series.get("error") or "no monthly series", "prices": {}, "attempts": series.get("attempts")}
    return {
        "status": "ok",
        "ticker": str(ticker).upper(),
        "currency": series.get("currency"),
        "prices": series["prices"],
        "observations": series["observations"],
        "provider": series.get("provider"),
        "attempts": series.get("attempts"),
    }


def _monthly_beta_from_series(
    stock_prices: dict,
    market_prices: dict,
    *,
    min_observations: int = 24,
    months: int | None = None,
    stock_currency=None,
    benchmark_currency=None,
    return_currency=None,
    fx_series=None,
) -> dict:
    """Compute OLS beta/correlation/R2 from aligned monthly log returns.

    When stock and benchmark currencies differ, both series are translated to a
    common ``return_currency`` (FX-consistent) before regression; a mixed-currency
    beta is suppressed (empty series -> ``error``) rather than computed.
    """
    if not stock_prices or not market_prices:
        return {"status": "error", "error": "missing monthly price series"}
    fx_warnings = []
    if stock_currency or benchmark_currency or return_currency:
        stock_prices, market_prices, fx_warnings = translate_beta_prices(
            stock_prices, market_prices, stock_currency=stock_currency, benchmark_currency=benchmark_currency, return_currency=return_currency, fx_series=fx_series
        )
        if not stock_prices or not market_prices:
            return {"status": "error", "error": "mixed-currency beta suppressed (FX unavailable)", "warnings": fx_warnings}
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


def _eodhd_daily_beta_windows(
    ticker: str,
    http: CachedHttpClient,
    as_of: datetime,
    *,
    selection: dict | None = None,
    listing_venue=None,
    trading_currency=None,
    return_currency=None,
    fx_series=None,
) -> dict:
    """Compute multiple short daily windows from any available daily history (Yahoo, then EODHD).

    Benchmark is resolved by exposure/venue/currency (not hardcoded SPY); where stock
    and benchmark currencies differ the series are FX-translated before regression.
    """
    try:
        benchmark = (selection or {}).get("benchmark_symbol") or "SPY"
        benchmark_currency = BENCHMARKS.get(benchmark, (None, benchmark))[0]
        stock_series = fetch_daily_history(venue_symbol(ticker, listing_venue) if listing_venue else ticker, http=http, as_of=as_of, lookback_days=370)
        market_series = fetch_daily_history(benchmark, http=http, as_of=as_of, lookback_days=370)
        if stock_series.get("status") != "ok" or market_series.get("status") != "ok":
            return {
                "status": "error",
                "error": stock_series.get("error") or market_series.get("error") or "daily history unavailable",
                "windows": {},
            }
        stock_map = stock_series["closes"]
        market_map = market_series["closes"]
        stock_map, market_map, _fx_warn = translate_beta_prices(
            stock_map,
            market_map,
            stock_currency=stock_series.get("currency") or trading_currency,
            benchmark_currency=market_series.get("currency") or benchmark_currency,
            return_currency=return_currency or trading_currency,
            fx_series=fx_series,
        )
        if not stock_map or not market_map:
            return {"status": "error", "error": "mixed-currency daily beta suppressed (FX unavailable)", "windows": {}}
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
        provider = stock_series.get("provider") or "provider"
        return {
            "status": "ok" if windows else "error",
            "windows": windows,
            "source": f"{provider} daily adjusted close vs {benchmark}",
            "provider_limitation": "Short daily windows are lower-confidence than monthly multi-year beta.",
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
    listing_venue = market.get("exchange")
    trading_currency = market.get("price_currency")
    return_currency = trading_currency
    selection = resolve_benchmark(listing_venue=listing_venue, trading_currency=trading_currency, return_currency=return_currency, economic_exposure=market.get("economic_exposure"))
    benchmark = selection["benchmark_symbol"]
    benchmark_currency = BENCHMARKS.get(benchmark, (None, benchmark))[0]
    spy = _yahoo_monthly_series(benchmark, http, as_of, 5)
    own_series = _yahoo_monthly_series(venue_symbol(ticker, listing_venue), http, as_of, 5)
    fx_series = market.get("fx_series")
    candidates = []
    if own_series.get("status") == "ok" and spy.get("status") == "ok":
        for years, suffix, min_obs in ((5, "monthly_5y", 36), (3, "monthly_3y", 24)):
            stats = _monthly_beta_from_series(
                own_series["prices"],
                spy["prices"],
                min_observations=min_obs,
                months=years * 12,
                stock_currency=own_series.get("currency") or trading_currency,
                benchmark_currency=spy.get("currency") or benchmark_currency,
                return_currency=return_currency,
                fx_series=fx_series,
            )
            if stats.get("status") == "ok":
                cand = {
                    "name": suffix,
                    "source": f"Yahoo Finance monthly adjusted close vs {benchmark}",
                    "window_years": years,
                    "benchmark": benchmark,
                    **stats,
                }
                cand["reliability"], cand["reliability_weight"] = _beta_reliability(cand)
                candidates.append(cand)
    eodhd_windows = _eodhd_daily_beta_windows(ticker, http, as_of, selection=selection, trading_currency=trading_currency, return_currency=return_currency, fx_series=fx_series)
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
        peer_stats = _monthly_beta_from_series(
            peer_series.get("prices") or {},
            spy.get("prices") or {},
            min_observations=36,
            months=60,
            stock_currency=peer_series.get("currency"),
            benchmark_currency=spy.get("currency") or benchmark_currency,
            return_currency=return_currency,
            fx_series=fx_series,
        )
        peer_row = {
            "peer": peer_ticker,
            "beta": peer_stats.get("beta") if peer_stats.get("status") == "ok" else None,
            "correlation": peer_stats.get("correlation") if peer_stats.get("status") == "ok" else None,
            "observations": peer_stats.get("observations") if peer_stats.get("status") == "ok" else peer_series.get("observations"),
            "window": "monthly_5y",
            "source": f"Yahoo Finance monthly adjusted close vs {benchmark}",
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
