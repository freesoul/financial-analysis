"""Shared, provider-agnostic market-data routing for the unified analysis pipeline.

The generic stock analysis historically depended exclusively on FMP for a listing price and
EODHD for a price/beta fallback. Both are single points of failure: an exhausted quota or an
HTTP 402/403 entitlement rejection at either provider wrote an apparently successful empty
report. This module routes listing prices, latest quotes and month-end adjustment series through
every configured source, classifies failures (quota, auth, missing symbol, timeout, unavailable
history) separately, degrades gracefully and never fabricates a value.

Routing order is tuned to spend free/keyless capacity first and to avoid hammering providers whose
quota is already known to be exhausted:

1. Yahoo Finance chart (keyless, most reliable for listing prices and long histories).
2. EODHD (paid EOD plan) only when a key is configured and its quota has not already failed.
3. Finnhub quote (free tier: US symbols only).
4. FMP (configured plan; US symbols).
5. Marketstack (EOD history / latest quote).

Every attempt is returned so reports can show which providers were tried and why one failed.
"""

from __future__ import annotations

import json
import urllib.parse
from datetime import UTC, datetime, timedelta
from statistics import median

from ..config import env
from ..data.http import CachedHttpClient
from ..data.providers import EodhdClient, FinnhubClient, FmpClient, MarketstackClient
from ..errors import AuthenticationError, MissingDataError, ProviderError, QuotaExhaustedError, ResponseTimeoutError

_YAHOO_CHART_HOSTS = ("query1", "query2")
_YAHOO_CLASSIFIED_ERRORS = {
    "quota": QuotaExhaustedError,
    "auth": AuthenticationError,
    "missing": MissingDataError,
    "timeout": ResponseTimeoutError,
    "other": ProviderError,
}

# Last observed outcome per provider for the running process. A quota/auth/entitlement failure is
# sticky so later steps reuse the cache instead of re-hitting a provider that already refused us.
_RUNTIME_AVAILABILITY: dict[str, str] = {}

_QUOTA_STATUSES = {402, 429}
_AUTH_STATUSES = {401, 403}
_MISSING_STATUSES = {404, 410}


def reset_provider_availability() -> None:
    """Clear sticky availability state (intended for tests and per-run isolation)."""
    _RUNTIME_AVAILABILITY.clear()


def _classify(status: int | None, exc: BaseException | None = None, *, reason: str | None = None) -> str:
    if status is not None:
        if status in _QUOTA_STATUSES:
            return "quota"
        if status in _AUTH_STATUSES:
            return "auth"
        if status in _MISSING_STATUSES:
            return "missing"
        if status in (408, 425) or (status is not None and status >= 500):
            return "timeout"
        if 200 <= status < 300:
            return "ok"
    if isinstance(exc, QuotaExhaustedError):
        return "quota"
    if isinstance(exc, AuthenticationError):
        return "auth"
    if isinstance(exc, MissingDataError):
        return "missing"
    if isinstance(exc, ResponseTimeoutError):
        return "timeout"
    return reason or "error"


def _diagnostic(category: str, status: int | None, message: str) -> str:
    label = {
        "quota": "quota/plan entitlement exhausted",
        "auth": "authentication/authorization failed",
        "missing": "symbol or data not found",
        "timeout": "timeout or transient error",
        "ok": "ok",
        "unavailable": "no value available",
        "error": "error",
    }.get(category, category)
    parts = []
    if status is not None:
        parts.append(f"HTTP {status}")
    parts.append(label)
    text = "; ".join(parts)
    if message and message not in (label, "ok"):
        text = f"{text} — {message}"
    return text


def _mark(provider: str, category: str) -> None:
    if category in {"quota", "auth"}:
        _RUNTIME_AVAILABILITY[provider] = category
    elif category == "ok":
        _RUNTIME_AVAILABILITY.pop(provider, None)


def _unavailable_reason(provider: str, category: str, status: int | None, exc: BaseException | None) -> str:
    label = {
        "quota": "quota/plan entitlement exhausted",
        "auth": "authentication/authorization failed",
        "missing": "symbol/data not found",
        "timeout": "timeout/transient failure",
    }.get(category, "failed")
    detail = f"HTTP {status}" if status is not None else (f"{type(exc).__name__}: {exc}" if exc else label)
    return f"{provider} unavailable ({label}; {detail})"


def _yahoo_symbol(ticker: str, exchange: str | None) -> str:
    """Map a ticker to a Yahoo chart symbol. US listings and unknown venues keep the bare ticker."""
    text = str(ticker or "").strip().upper()
    if not text:
        raise ProviderError("empty ticker")
    if "." in text or text.startswith("^") or "=" in text:
        return text
    venue = str(exchange or "").strip().upper()
    suffix = {
        "LSE": ".L",
        "LONDON": ".L",
        "XETRA": ".DE",
        "FRANKFURT": ".DE",
        "PARIS": ".PA",
        "EURONEXT": ".PA",
        "AMSTERDAM": ".AS",
        "MILAN": ".MI",
        "MADRID": ".MC",
        "SIX": ".SW",
        "SWISS": ".SW",
        "TORONTO": ".TO",
        "TSX": ".TO",
        "ASX": ".AX",
        "HKEX": ".HK",
        "HONG KONG": ".HK",
        "TOKYO": ".T",
        "TSE": ".T",
    }.get(venue)
    return f"{text}{suffix}" if suffix else text


def _eodhd_symbol(ticker: str, exchange: str | None) -> str:
    text = str(ticker or "").strip().upper()
    if "." in text:
        return text
    venue = str(exchange or "").strip().upper()
    us_venues = {"NASDAQ", "NYSE", "AMEX", "NYSE ARCA", "ARCA", "BATS", "CBOE", "OTC", "", "US", "NYSEAMERICAN", "NYSE MKT"}
    if venue in us_venues:
        return f"{text}.US"
    suffix = {"LSE": ".LSE", "XETRA": ".XETRA", "PARIS": ".PA", "AMSTERDAM": ".AS", "TORONTO": ".TO", "TSX": ".TO", "ASX": ".AU", "TOKYO": ".T", "HKEX": ".HK"}.get(venue)
    return f"{text}{suffix}" if suffix else f"{text}.US"


def _recency_status(latest_date: str | None, as_of: datetime) -> str:
    if not latest_date:
        return "unknown"
    try:
        latest = datetime.fromisoformat(str(latest_date)).date()
    except ValueError:
        return "unknown"
    if latest > as_of.date():
        return "after_requested_cutoff"
    staleness = (as_of.date() - latest).days
    if staleness <= 7:
        return "current"
    if staleness <= 45:
        return "slightly_stale"
    return "stale"


# --- Yahoo -----------------------------------------------------------------------------------


def _fetch_yahoo_chart(http: CachedHttpClient, symbol: str, *, interval: str, period1: int, period2: int) -> dict:
    """Query Yahoo's keyless chart endpoint (query1 then query2) and return parsed rows."""
    encoded = urllib.parse.quote(symbol, safe="=^.")
    attempts = []
    last: dict = {"status": "error", "dates": [], "adj_close": [], "close": []}
    for host in _YAHOO_CHART_HOSTS:
        url = (
            f"https://{host}.finance.yahoo.com/v8/finance/chart/{encoded}"
            f"?period1={period1}&period2={period2}&interval={interval}&events=div%2Csplit"
        )
        try:
            response = http.get(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
        except (ProviderError, ValueError, KeyError, OSError) as exc:
            category = _classify(None, exc)
            attempts.append({"host": host, "status": "error", "category": category, "error": f"{type(exc).__name__}: {exc}"})
            last = {"status": "error", "dates": [], "adj_close": [], "close": [], "category": category}
            continue
        if response.status != 200:
            category = _classify(response.status)
            attempts.append({"host": host, "status": f"http_{response.status}", "category": category})
            last = {"status": "error", "dates": [], "adj_close": [], "close": [], "category": category, "http_status": response.status}
            continue
        try:
            payload = json.loads(response.text())
        except (TypeError, ValueError):
            attempts.append({"host": host, "status": "invalid_json", "category": "error"})
            last = {"status": "error", "dates": [], "adj_close": [], "close": [], "category": "error"}
            continue
        chart = payload.get("chart") or {}
        if chart.get("error"):
            attempts.append({"host": host, "status": "not_found", "category": "missing"})
            last = {"status": "missing", "dates": [], "adj_close": [], "close": [], "category": "missing"}
            continue
        result = (chart.get("result") or [None])[0]
        if not result:
            attempts.append({"host": host, "status": "empty", "category": "missing"})
            last = {"status": "missing", "dates": [], "adj_close": [], "close": [], "category": "missing"}
            continue
        meta = result.get("meta") or {}
        timestamps = result.get("timestamp") or []
        indicators = result.get("indicators") or {}
        quote = (indicators.get("quote") or [{}])[0]
        adj = (((indicators.get("adjclose") or [{}])[0]).get("adjclose")) or quote.get("close") or []
        close = quote.get("close") or adj
        dates, adj_close, raw_close = [], [], []
        for i, ts in enumerate(timestamps):
            a = adj[i] if i < len(adj) else None
            c = close[i] if i < len(close) else None
            try:
                a_val = float(a)
            except (TypeError, ValueError):
                continue
            if a_val <= 0:
                continue
            try:
                c_val = float(c) if c is not None else a_val
            except (TypeError, ValueError):
                c_val = a_val
            dates.append(datetime.fromtimestamp(float(ts), tz=UTC).date().isoformat())
            adj_close.append(a_val)
            raw_close.append(c_val)
        attempts.append({"host": host, "status": "ok" if dates else "empty", "category": "ok" if dates else "missing"})
        if not dates:
            last = {"status": "missing", "dates": [], "adj_close": [], "close": [], "category": "missing"}
            continue
        return {
            "status": "ok",
            "dates": dates,
            "adj_close": adj_close,
            "close": raw_close,
            "currency": meta.get("currency"),
            "regular_market_price": meta.get("regularMarketPrice"),
            "regular_market_time": meta.get("regularMarketTime"),
            "source_url": response.url,
            "retrieved_at": response.retrieved_at.isoformat().replace("+00:00", "Z"),
            "sha256": response.sha256,
            "http_status": response.status,
            "attempts": attempts,
        }
    return {**last, "attempts": attempts}


# --- Attempt result helper -------------------------------------------------------------------


def _result(
    *,
    provider: str,
    category: str,
    price: float | None = None,
    currency: str | None = None,
    latest_date: str | None = None,
    market_cap: float | None = None,
    beta: float | None = None,
    source_url: str | None = None,
    retrieved_at: str | None = None,
    sha256: str | None = None,
    diagnostic: str | None = None,
    extra: dict | None = None,
) -> dict:
    payload = {
        "provider": provider,
        "outcome": category,
        "ok": category == "ok",
        "price": price,
        "currency": currency,
        "latest_date": latest_date,
        "market_cap": market_cap,
        "beta": beta,
        "source_url": source_url,
        "retrieved_at": retrieved_at,
        "sha256": sha256,
        "diagnostic": diagnostic or ("ok" if category == "ok" else None),
    }
    if extra:
        payload.update(extra)
    return payload


def _maybe_skip(provider: str) -> dict | None:
    category = _RUNTIME_AVAILABILITY.get(provider)
    if not category:
        return None
    return _result(provider=provider, category=category, diagnostic=_diagnostic(category, None, "skipped after earlier failure in this run"))


# --- Individual provider price attempts ------------------------------------------------------


def _attempt_yahoo(http: CachedHttpClient, ticker: str, exchange: str | None, as_of: datetime) -> dict:
    symbol = _yahoo_symbol(ticker, exchange)
    period2 = int(as_of.timestamp())
    period1 = int((as_of - timedelta(days=21)).timestamp())
    try:
        chart = _fetch_yahoo_chart(http, symbol, interval="1d", period1=period1, period2=period2)
    except Exception as exc:  # pylint: disable=broad-exception-caught
        category = _classify(None, exc)
        _mark("yahoo", category)
        return _result(provider="yahoo", category=category, diagnostic=_diagnostic(category, None, f"{type(exc).__name__}: {exc}"), extra={"symbol": symbol})
    if chart.get("status") != "ok":
        category = chart.get("category") or "missing"
        _mark("yahoo", category)
        return _result(
            provider="yahoo",
            category=category,
            diagnostic=_diagnostic(category, chart.get("http_status"), "Yahoo chart returned no usable rows"),
            extra={"symbol": symbol, "attempts": chart.get("attempts")},
        )
    latest_date = chart["dates"][-1]
    price = chart["close"][-1] if chart["close"] else chart["adj_close"][-1]
    regular_price = chart.get("regular_market_price")
    regular_time = chart.get("regular_market_time")
    if regular_price:
        try:
            regular_date = datetime.fromtimestamp(float(regular_time), tz=UTC).date().isoformat() if regular_time else latest_date
            if regular_date <= as_of.date():
                price = float(regular_price)
                latest_date = regular_date
        except (TypeError, ValueError, OSError):
            pass
    _mark("yahoo", "ok")
    return _result(
        provider="yahoo",
        category="ok",
        price=float(price),
        currency=(chart.get("currency") or None),
        latest_date=latest_date,
        source_url=chart.get("source_url"),
        retrieved_at=chart.get("retrieved_at"),
        sha256=chart.get("sha256"),
        extra={"symbol": symbol, "attempts": chart.get("attempts")},
    )


def _attempt_eodhd(http: CachedHttpClient, ticker: str, exchange: str | None, as_of: datetime) -> dict:
    symbol = _eodhd_symbol(ticker, exchange)
    if not env("EODHD_API_KEY"):
        return _result(provider="eodhd", category="unavailable", diagnostic=_diagnostic("unavailable", None, "EODHD API key not configured"), extra={"symbol": symbol})
    to_date = as_of.date().isoformat()
    from_date = (as_of.date() - timedelta(days=14)).isoformat()
    try:
        payload = EodhdClient(http, env("EODHD_API_KEY")).eod(symbol, from_date, to_date, limit_rows=10)
    except (ProviderError, ValueError, KeyError, OSError) as exc:
        status = int(getattr(exc, "status", 0) or 0) or _status_from_message(exc)
        category = _classify(status, exc)
        _mark("eodhd", category)
        return _result(provider="eodhd", category=category, diagnostic=_diagnostic(category, status, str(exc)[:200]), extra={"symbol": symbol})
    latest = payload.get("latest") or {}
    raw_price = latest.get("adjusted_close") if latest.get("adjusted_close") is not None else latest.get("close")
    try:
        price = float(raw_price)
    except (TypeError, ValueError):
        category = "missing"
        _mark("eodhd", category)
        return _result(provider="eodhd", category=category, diagnostic=_diagnostic(category, None, "EODHD returned no close price"), extra={"symbol": symbol})
    _mark("eodhd", "ok")
    return _result(
        provider="eodhd",
        category="ok",
        price=price,
        currency="USD" if symbol.endswith(".US") else None,
        latest_date=latest.get("date"),
        source_url=payload.get("source_url"),
        retrieved_at=payload.get("retrieved_at"),
        sha256=payload.get("sha256"),
        extra={"symbol": symbol},
    )


def _attempt_finnhub(http: CachedHttpClient, ticker: str, exchange: str | None, as_of: datetime) -> dict:
    if not env("FINNHUB_API_KEY"):
        return _result(provider="finnhub", category="unavailable", diagnostic=_diagnostic("unavailable", None, "Finnhub API key not configured"))
    symbol = _yahoo_symbol(ticker, exchange)  # Finnhub uses bare US tickers / dotted venue symbols like Yahoo
    try:
        quote = FinnhubClient(http, env("FINNHUB_API_KEY")).quote(symbol)
    except (ProviderError, ValueError, KeyError, OSError) as exc:
        status = int(getattr(exc, "status", 0) or 0) or _status_from_message(exc)
        category = _classify(status, exc)
        _mark("finnhub", category)
        return _result(provider="finnhub", category=category, diagnostic=_diagnostic(category, status, str(exc)[:200]), extra={"symbol": symbol})
    ts = quote.get("timestamp")
    latest_date = None
    if ts:
        try:
            latest_date = datetime.fromtimestamp(float(ts), tz=UTC).date().isoformat()
        except (TypeError, ValueError, OSError):
            latest_date = None
    _mark("finnhub", "ok")
    return _result(
        provider="finnhub",
        category="ok",
        price=float(quote["current"]),
        currency=None,
        latest_date=latest_date,
        source_url=quote.get("source_url"),
        retrieved_at=quote.get("retrieved_at"),
        sha256=quote.get("sha256"),
        extra={"symbol": symbol},
    )


def _attempt_fmp(http: CachedHttpClient, ticker: str, exchange: str | None, as_of: datetime) -> dict:
    if not env("FMP_API_KEY"):
        return _result(provider="fmp", category="unavailable", diagnostic=_diagnostic("unavailable", None, "FMP API key not configured"))
    symbol = str(ticker).strip().upper()
    try:
        profile = FmpClient(http, env("FMP_API_KEY")).profile(symbol)
    except (ProviderError, ValueError, KeyError, OSError) as exc:
        status = int(getattr(exc, "status", 0) or 0) or _status_from_message(exc)
        category = _classify(status, exc)
        _mark("fmp", category)
        return _result(provider="fmp", category=category, diagnostic=_diagnostic(category, status, str(exc)[:200]), extra={"symbol": symbol})
    if profile.get("price") is None:
        _mark("fmp", "ok")
        return _result(provider="fmp", category="missing", diagnostic=_diagnostic("missing", None, "FMP profile missing price"), extra={"symbol": symbol})
    _mark("fmp", "ok")
    market_cap = profile.get("market_cap")
    return _result(
        provider="fmp",
        category="ok",
        price=float(profile["price"]),
        currency=profile.get("currency"),
        latest_date=None,
        market_cap=float(market_cap) if market_cap is not None else None,
        beta=float(profile["beta"]) if profile.get("beta") is not None else None,
        source_url=profile.get("source_url"),
        retrieved_at=profile.get("retrieved_at"),
        sha256=profile.get("sha256"),
        extra={
            "symbol": symbol,
            "profile": {
                "company_name": profile.get("company_name"),
                "exchange": profile.get("exchange"),
                "industry": profile.get("industry"),
                "sector": profile.get("sector"),
                "country": profile.get("country"),
                "description": profile.get("description"),
                "employees": profile.get("employees"),
                "cik": profile.get("cik"),
            },
        },
    )


def _attempt_marketstack(http: CachedHttpClient, ticker: str, exchange: str | None, as_of: datetime) -> dict:
    if not env("MARKETSTACK_API_KEY"):
        return _result(provider="marketstack", category="unavailable", diagnostic=_diagnostic("unavailable", None, "Marketstack API key not configured"))
    symbol = _eodhd_symbol(ticker, exchange)
    try:
        payload = MarketstackClient(http, env("MARKETSTACK_API_KEY")).eod_latest([symbol])
    except (ProviderError, ValueError, KeyError, OSError) as exc:
        status = int(getattr(exc, "status", 0) or 0) or _status_from_message(exc)
        category = _classify(status, exc)
        _mark("marketstack", category)
        return _result(provider="marketstack", category=category, diagnostic=_diagnostic(category, status, str(exc)[:200]), extra={"symbol": symbol})
    rows = payload.get("rows") or []
    close = None
    latest_date = None
    for row in rows:
        raw = row.get("close") if row.get("close") is not None else row.get("adj_close")
        if raw is None:
            continue
        try:
            close = float(raw)
        except (TypeError, ValueError):
            continue
        latest_date = row.get("date")
        break
    if close is None:
        _mark("marketstack", "ok")
        return _result(provider="marketstack", category="missing", diagnostic=_diagnostic("missing", None, "Marketstack returned no close price"), extra={"symbol": symbol})
    _mark("marketstack", "ok")
    return _result(
        provider="marketstack",
        category="ok",
        price=close,
        currency="USD" if symbol.endswith(".US") else None,
        latest_date=latest_date,
        source_url=payload.get("source_url"),
        retrieved_at=payload.get("retrieved_at"),
        sha256=payload.get("sha256"),
        extra={"symbol": symbol},
    )


def _status_from_message(exc: BaseException) -> int | None:
    """Recover the HTTP status from a service-level ProviderError message when no attribute is set."""
    text = str(exc)
    marker = "HTTP "
    idx = text.find(marker)
    if idx < 0:
        return None
    digits = ""
    for char in text[idx + len(marker):]:
        if char.isdigit():
            digits += char
        else:
            break
    return int(digits) if digits else None


_PRICE_ROUTES = {
    "yahoo": _attempt_yahoo,
    "eodhd": _attempt_eodhd,
    "finnhub": _attempt_finnhub,
    "fmp": _attempt_fmp,
    "marketstack": _attempt_marketstack,
}


def fetch_listing_price(
    ticker: str,
    *,
    http: CachedHttpClient,
    as_of: datetime,
    exchange: str | None = None,
    prefer_fmp_profile: bool = True,
) -> dict:
    """Resolve a listing price through every configured provider, recording each attempt.

    Returns a dict with ``price`` (or ``None``), ``provider`` selection, ``currency``,
    ``market_cap``/``beta`` when a profile source supplies them, ``attempts`` (ordered), the selected
    attempt, ``quote_state`` (``ok``/``unavailable``) and ``diagnostics`` (human-readable reasons).
    """
    order = ["fmp", "yahoo", "eodhd", "finnhub", "marketstack"] if prefer_fmp_profile else ["yahoo", "eodhd", "finnhub", "fmp", "marketstack"]
    attempts: list[dict] = []
    for provider in order:
        skipped = _maybe_skip(provider)
        if skipped is not None:
            attempts.append(skipped)
            continue
        attempt = _PRICE_ROUTES[provider](http, ticker, exchange, as_of)
        attempts.append(attempt)
        if attempt["ok"] and attempt.get("price") is not None:
            diagnostics = [
                _diagnostic(row["outcome"], None, f"{row['provider']}: {row.get('diagnostic') or row['outcome']}")
                for row in attempts
                if not row["ok"] and row["outcome"] != "unavailable"
            ]
            return {
                "ticker": str(ticker).upper(),
                "price": attempt["price"],
                "currency": attempt.get("currency"),
                "provider": attempt["provider"],
                "latest_date": attempt.get("latest_date"),
                "recency": _recency_status(attempt.get("latest_date"), as_of),
                "market_cap": attempt.get("market_cap"),
                "beta": attempt.get("beta"),
                "profile": attempt.get("profile"),
                "source_url": attempt.get("source_url"),
                "retrieved_at": attempt.get("retrieved_at"),
                "sha256": attempt.get("sha256"),
                "attempts": attempts,
                "diagnostics": diagnostics,
                "quote_state": "ok",
                "fallback_used": attempt["provider"] != order[0],
            }
    diagnostics = [
        _diagnostic(row["outcome"], None, f"{row['provider']}: {row.get('diagnostic') or row['outcome']}")
        for row in attempts
        if row["outcome"] != "unavailable"
    ] or ["no market-data provider produced a listing price"]
    return {
        "ticker": str(ticker).upper(),
        "price": None,
        "currency": None,
        "provider": None,
        "latest_date": None,
        "recency": "unavailable",
        "market_cap": None,
        "beta": None,
        "profile": None,
        "source_url": None,
        "retrieved_at": None,
        "sha256": None,
        "attempts": attempts,
        "diagnostics": diagnostics,
        "quote_state": "unavailable",
        "fallback_used": True,
    }


# --- Month-end series (beta, peer betas, price history) --------------------------------------


def fetch_month_end_series(
    ticker: str,
    *,
    http: CachedHttpClient,
    as_of: datetime,
    lookback_years: int,
    exchange: str | None = None,
) -> dict:
    """Fetch month-end closes keyed ``YYYY-MM`` for beta history, degrading across providers."""
    attempts: list[dict] = []
    symbol = _yahoo_symbol(ticker, exchange)
    period2 = int(as_of.timestamp())
    period1 = int((as_of - timedelta(days=int(365.25 * lookback_years))).timestamp())
    try:
        chart = _fetch_yahoo_chart(http, symbol, interval="1mo", period1=period1, period2=period2)
    except Exception as exc:  # pylint: disable=broad-exception-caught
        category = _classify(None, exc)
        attempts.append({"provider": "yahoo", "outcome": category, "diagnostic": f"{type(exc).__name__}: {exc}"})
        chart = {"status": "error", "category": category}
    prices: dict[str, float] = {}
    currency = None
    if chart.get("status") == "ok":
        currency = chart.get("currency")
        for day, close in zip(chart["dates"], chart["adj_close"], strict=False):
            if close and close > 0:
                month = str(day)[:7]
                prices[month] = float(close)
        attempts.append({"provider": "yahoo", "outcome": "ok", "diagnostic": f"ok ({len(prices)} monthly observations)"})
    else:
        attempts.append({"provider": "yahoo", "outcome": chart.get("category") or "missing", "diagnostic": "Yahoo monthly chart returned no usable rows"})
    if len(prices) >= 24:
        return {"status": "ok", "provider": "yahoo", "currency": currency, "prices": prices, "observations": len(prices), "attempts": attempts}
    # EODHD monthly fallback when a key exists and quota is not already known-exhausted.
    if env("EODHD_API_KEY") and "eodhd" not in _RUNTIME_AVAILABILITY:
        eod_symbol = _eodhd_symbol(ticker, exchange)
        try:
            from_date = (as_of.date() - timedelta(days=int(365.25 * lookback_years))).isoformat()
            payload = EodhdClient(http, env("EODHD_API_KEY")).eod(eod_symbol, from_date, as_of.date().isoformat(), limit_rows=100000)
            eod_prices: dict[str, float] = {}
            for row in payload.get("rows", []):
                raw = row.get("adjusted_close") if row.get("adjusted_close") is not None else row.get("close")
                try:
                    value = float(raw)
                except (TypeError, ValueError):
                    continue
                if value > 0 and row.get("date"):
                    # Keep the last observed close for each month.
                    eod_prices[str(row["date"])[:7]] = value
            if len(eod_prices) >= 24:
                _mark("eodhd", "ok")
                attempts.append({"provider": "eodhd", "outcome": "ok", "diagnostic": f"ok ({len(eod_prices)} monthly observations)"})
                return {"status": "ok", "provider": "eodhd", "currency": None, "prices": eod_prices, "observations": len(eod_prices), "attempts": attempts}
            attempts.append({"provider": "eodhd", "outcome": "missing", "diagnostic": f"insufficient EODHD monthly history ({len(eod_prices)})"})
        except (ProviderError, ValueError, KeyError, OSError) as exc:
            category = _classify(_status_from_message(exc), exc)
            _mark("eodhd", category)
            attempts.append({"provider": "eodhd", "outcome": category, "diagnostic": _diagnostic(category, None, str(exc)[:160])})
    reason = f"insufficient monthly history from all providers ({len(prices)} Yahoo observations)"
    return {"status": "error", "provider": None, "currency": currency, "prices": prices, "observations": len(prices), "attempts": attempts, "error": reason}


def fetch_daily_history(
    ticker: str,
    *,
    http: CachedHttpClient,
    as_of: datetime,
    lookback_days: int = 370,
    exchange: str | None = None,
) -> dict:
    """Fetch a daily {date: close} history for short-window beta, degrading across providers."""
    symbol = _yahoo_symbol(ticker, exchange)
    period2 = int(as_of.timestamp())
    period1 = int((as_of - timedelta(days=lookback_days)).timestamp())
    try:
        chart = _fetch_yahoo_chart(http, symbol, interval="1d", period1=period1, period2=period2)
        if chart.get("status") == "ok":
            closes = {day: float(adj) for day, adj in zip(chart["dates"], chart["adj_close"], strict=False) if adj and adj > 0}
            if len(closes) >= 60:
                return {"status": "ok", "provider": "yahoo", "closes": closes, "observations": len(closes)}
            yahoo_reason = f"Yahoo daily history insufficient ({len(closes)})"
        else:
            yahoo_reason = "Yahoo daily chart unavailable"
    except Exception as exc:  # pylint: disable=broad-exception-caught
        yahoo_reason = f"{type(exc).__name__}: {exc}"
    if env("EODHD_API_KEY") and "eodhd" not in _RUNTIME_AVAILABILITY:
        try:
            payload = EodhdClient(http, env("EODHD_API_KEY")).eod(
                _eodhd_symbol(ticker, exchange), (as_of.date() - timedelta(days=lookback_days)).isoformat(), as_of.date().isoformat(), limit_rows=400
            )
            closes = {}
            for row in payload.get("rows", []):
                raw = row.get("adjusted_close") if row.get("adjusted_close") is not None else row.get("close")
                try:
                    value = float(raw)
                except (TypeError, ValueError):
                    continue
                if value > 0 and row.get("date"):
                    closes[str(row["date"])] = value
            if len(closes) >= 60:
                return {"status": "ok", "provider": "eodhd", "closes": closes, "observations": len(closes)}
            return {"status": "error", "provider": None, "closes": {}, "error": f"{yahoo_reason}; EODHD daily history insufficient ({len(closes)})"}
        except (ProviderError, ValueError, KeyError, OSError) as exc:
            _mark("eodhd", _classify(_status_from_message(exc), exc))
            return {"status": "error", "provider": None, "closes": {}, "error": f"{yahoo_reason}; EODHD {type(exc).__name__}: {str(exc)[:120]}"}
    return {"status": "error", "provider": None, "closes": {}, "error": yahoo_reason}


def beta_from_daily_closes(stock: dict[str, float], market: dict[str, float]) -> dict:
    """OLS beta over aligned daily log returns (used for the short-window fallback)."""
    dates = sorted(set(stock) & set(market))
    if len(dates) < 60:
        return {"status": "error", "beta": None, "error": f"insufficient aligned daily observations: {len(dates)}"}
    sr = [__import__("math").log(stock[dates[i]] / stock[dates[i - 1]]) for i in range(1, len(dates))]
    mr = [__import__("math").log(market[dates[i]] / market[dates[i - 1]]) for i in range(1, len(dates))]
    mean_s = sum(sr) / len(sr)
    mean_m = sum(mr) / len(mr)
    cov = sum((a - mean_s) * (b - mean_m) for a, b in zip(sr, mr, strict=True))
    var = sum((b - mean_m) ** 2 for b in mr)
    var_s = sum((a - mean_s) ** 2 for a in sr)
    if var <= 0 or var_s <= 0:
        return {"status": "error", "beta": None, "error": "zero return variance"}
    corr = cov / __import__("math").sqrt(var * var_s)
    return {"status": "ok", "beta": cov / var, "correlation": corr, "r_squared": corr**2, "observations": len(sr), "window_days": len(dates)}


def correlation_matrix_median(values: list[float]) -> float | None:
    """Median helper retained for peer beta aggregation callers."""
    return median(values) if values else None
