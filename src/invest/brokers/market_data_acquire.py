# pylint: disable=too-many-locals,too-many-branches
"""Automatic historical market-data acquisition for the real portfolio.

Reuses the keyless Yahoo Finance chart endpoint proven in
``scripts/fetch_real_portfolio_data.py`` to build the ``market_data`` dict the
existing risk engine consumes (``prices``, ``fx``, ``benchmark``, ``risk_free``).
Series/keys are matched to portfolio lots by symbol and listing id. The module
is provider-agnostic: callers supply an ``http_get(url)->bytes`` callable so tests
run offline and production uses a real fetcher.
"""

from __future__ import annotations

import json
import urllib.parse
from datetime import UTC, date, datetime, timedelta

YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?period1={p1}&period2={p2}&interval=1d&events=div%2Csplit"
DEFAULT_LOOKBACK_YEARS = 10
DEFAULT_BENCHMARK = "ACWI"  # broad global equity ETF; diversified proxy for market
DEFAULT_RISK_FREE = "^IRX"  # 13-week T-bill yield proxy


# Exchange code -> Yahoo suffix. Only well-known mappings are applied; unknown
# exchanges leave the symbol unsuffixed (the fetch then fails honestly).
_EXCHANGE_SUFFIX = {
    "SBF": ".PA",
    "PAR": ".PA",
    "IBIS": ".DE",
    "IBIS2": ".DE",
    "FWB": ".DE",
    "FWB2": ".DE",
    "GETTEX": ".DE",
    "GETTEX2": ".DE",
    "TRADEGATE": ".DE",
    "XETRA": ".DE",
    "TDG": ".DE",
    "AEB": ".AS",
    "AMS": ".AS",
    "BVME": ".MI",
    "MIL": ".MI",
    "MTAA": ".MI",
    "LSE": ".L",
    "LSEETF": ".L",
    "IOB": ".L",
    "SWX": ".SW",
    "EBS": ".SW",
    "SIX": ".SW",
    "BM": ".MC",
    "MCE": ".MC",
    "NYE": "",
    "NYSE": "",
    "NASDAQ": "",
    "ARCA": "",
    "AMEX": "",
    "BATS": "",
    "SMART": "",
}
_CRYPTO = {"BTC", "ETH", "SOL", "XRP", "ADA", "DOGE", "LTC", "BNB", "XLM", "DOT", "AVAX", "LINK"}


def yahoo_symbol(symbol: str | None, currency: str | None = None, exchange: str | None = None) -> str | None:
    """Map a portfolio symbol to a Yahoo chart symbol using the listing exchange."""
    if not symbol:
        return None
    text = str(symbol).strip()
    if not text or len(text) > 20:
        return None
    if str(exchange or "").upper() in {"ZEROHASH", "ZEROHASHE"} or (str(currency or "").upper() == "USD" and text.upper() in _CRYPTO):
        base = text.upper().replace(" CRYPTO", "")
        return f"{base}-USD"
    if "." in text or text.startswith("^"):
        return text  # already a qualified/benchmark symbol
    suffix = _EXCHANGE_SUFFIX.get(str(exchange or "").upper())
    if suffix is None:
        return text  # unknown exchange: try bare symbol, resolve honestly on failure
    return f"{text}{suffix}"


def parse_chart(payload: bytes) -> dict:
    """Parse a Yahoo chart response into {dates, adj_close, close, currency, splits, dividends}."""
    data = json.loads(payload)
    result = (data.get("chart") or {}).get("result") or []
    if not result:
        return {"status": "empty", "dates": [], "adj_close": []}
    node = result[0]
    meta = node.get("meta") or {}
    timestamps = node.get("timestamp") or []
    indicators = node.get("indicators") or {}
    adj = ((indicators.get("adjclose") or [{}])[0]).get("adjclose") or (indicators.get("quote") or [{}])[0].get("close") or []
    close = (indicators.get("quote") or [{}])[0].get("close") or adj
    dates, adj_close, raw_close = [], [], []
    for i, ts in enumerate(timestamps):
        a = adj[i] if i < len(adj) else None
        c = close[i] if i < len(close) else None
        if a is None or a <= 0:
            continue
        dates.append(datetime.fromtimestamp(float(ts), tz=UTC).date().isoformat())
        adj_close.append(round(float(a), 6))
        raw_close.append(round(float(c), 6) if c is not None else None)
    return {"status": "ok" if dates else "empty", "dates": dates, "adj_close": adj_close, "close": raw_close, "currency": meta.get("currency")}


def fetch_series(http_get, symbol: str, *, lookback_years: int = DEFAULT_LOOKBACK_YEARS, end: date | None = None) -> dict:
    """Fetch one daily adjusted-close series via the Yahoo chart endpoint."""
    end = end or date.today()
    start = end - timedelta(days=365 * lookback_years + 10)
    p1 = int(datetime(start.year, start.month, start.day, tzinfo=UTC).timestamp())
    p2 = int(datetime(end.year, end.month, end.day, tzinfo=UTC).timestamp())
    url = YAHOO_CHART.format(symbol=urllib.parse.quote(symbol), p1=p1, p2=p2)
    try:
        payload = http_get(url)
    except Exception:  # pylint: disable=broad-exception-caught
        return {"status": "error", "dates": [], "adj_close": [], "source_url": url}
    parsed = parse_chart(payload)
    parsed["source_url"] = url
    parsed["symbol"] = symbol
    return parsed


def _rows(dates, values) -> list[dict]:
    return [{"date": d, "close": v, "adjusted": True} for d, v in zip(dates, values, strict=False) if v is not None]


def fx_pairs(portfolio: dict) -> list[str]:
    """Return foreign currencies needing FX vs the portfolio base."""
    base = str(portfolio.get("base_currency") or "EUR").upper()
    currencies = set()
    for lot in portfolio.get("lots", []):
        for key in ("market_value_currency", "currency", "cost_currency"):
            cur = str(lot.get(key) or "").upper()
            if len(cur) == 3 and cur != base:
                currencies.add(cur)
    for cash in portfolio.get("cash_positions", []):
        cur = str(cash.get("currency") or "").upper()
        if len(cur) == 3 and cur != base:
            currencies.add(cur)
    return sorted(currencies)


def yahoo_fx_symbol(currency: str, base: str) -> str:
    """Yahoo FX symbol giving units of ``currency`` per unit of ``base`` (e.g. EURUSD=X)."""
    return f"{base.upper()}{currency.upper()}=X"


def build_market_data(
    portfolio: dict,
    http_get,
    *,
    as_of: date | None = None,
    lookback_years: int = DEFAULT_LOOKBACK_YEARS,
    benchmark: str = DEFAULT_BENCHMARK,
    risk_free: str = DEFAULT_RISK_FREE,
    include_fx: bool = True,
) -> dict:
    """Build a risk-engine ``market_data`` dict for the portfolio's real holdings.

    Prices are keyed by symbol and listing id so the engine can match lots.
    FX series are stored base-per-unit (portfolio convention). Missing symbols
    are reported, never silently substituted.
    """
    as_of = as_of or date.today()
    base = str(portfolio.get("base_currency") or "EUR").upper()
    prices: dict[str, list[dict]] = {}
    instrument_metadata: dict[str, dict] = {}
    coverage = {"requested": 0, "fetched": 0, "missing": []}
    seen: set[str] = set()

    instruments = portfolio.get("instruments") or {}
    listings = portfolio.get("listings") or {}

    def _lot_symbol(lot):
        inst = instruments.get(lot.get("instrument_id")) or {}
        lst = listings.get(lot.get("listing_id")) or {}
        return lot.get("symbol") or inst.get("symbol") or lst.get("ticker")

    for lot in portfolio.get("lots", []):
        symbol = _lot_symbol(lot)
        listing_id = lot.get("listing_id")
        currency = lot.get("market_value_currency") or lot.get("currency")
        key = str(symbol or listing_id or lot.get("instrument_id") or "")
        if not key or key in seen:
            continue
        seen.add(key)
        coverage["requested"] += 1
        exchange = (listings.get(lot.get("listing_id")) or {}).get("exchange")
        ysym = yahoo_symbol(symbol, currency, exchange)
        if not ysym:
            coverage["missing"].append({"symbol": symbol, "listing_id": listing_id, "reason": "no_symbol"})
            continue
        series = fetch_series(http_get, ysym, lookback_years=lookback_years, end=as_of)
        if series["status"] != "ok" or not series["dates"]:
            coverage["missing"].append({"symbol": symbol, "yahoo": ysym, "reason": series["status"]})
            continue
        rows = _rows(series["dates"], series["adj_close"])
        for alias in (symbol, str(symbol).upper() if symbol else None, listing_id, lot.get("instrument_id")):
            if alias:
                prices[str(alias)] = rows
        instrument_metadata[key] = {"currency": series.get("currency") or currency, "source": "yahoo_chart", "symbol": symbol}
        coverage["fetched"] += 1

    market = {"prices": prices, "instrument_metadata": instrument_metadata, "source": "yahoo_chart_auto", "as_of": as_of.isoformat()}

    # Benchmark
    bench = fetch_series(http_get, benchmark, lookback_years=lookback_years, end=as_of)
    if bench["status"] == "ok" and bench["dates"]:
        market["benchmark"] = {"symbol": benchmark, "series": _rows(bench["dates"], bench["adj_close"]), "source": "yahoo_chart"}

    # Risk-free (annualised yield proxy as a price series is not a return; expose annual via config hint)
    rf = fetch_series(http_get, risk_free, lookback_years=lookback_years, end=as_of)
    if rf["status"] == "ok" and rf["dates"]:
        market["risk_free"] = {
            "symbol": risk_free,
            "series": _rows(rf["dates"], rf["close"]),
            "source": "yahoo_chart",
            "note": "yield index level; engine applies annual risk-free from config unless valid returns provided",
        }

    # FX (base-per-unit)
    if include_fx:
        fx: dict[str, list[dict]] = {}
        for currency in fx_pairs(portfolio):
            fx_sym = yahoo_fx_symbol(currency, base)  # units currency per base
            series = fetch_series(http_get, fx_sym, lookback_years=lookback_years, end=as_of)
            if series["status"] == "ok" and series["dates"]:
                # invert: base per unit of currency
                rows = [{"date": d, "rate": (1.0 / v) if v else None, "source": "yahoo_fx"} for d, v in zip(series["dates"], series["adj_close"], strict=False) if v]
                fx[currency] = [row for row in rows if row["rate"]]
        if fx:
            market["fx"] = fx

    market["coverage"] = coverage
    return market
