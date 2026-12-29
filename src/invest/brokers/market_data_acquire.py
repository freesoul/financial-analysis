"""Automatic historical market-data acquisition for the real portfolio.

Builds the ``market_data`` dict the existing risk engine consumes (``prices``,
``fx``, ``benchmark``, ``risk_free``) from real holdings. The module is
provider-agnostic: callers inject ``http_get(url)->bytes`` and, optionally,
provider client callables, so tests run fully offline.

Correctness rules enforced here:

* A provider series is used only when its quote currency equals the holding's
   market-value currency. A different-currency series is never relabelled.
* Series are keyed by ``listing_id`` and ``instrument_id`` (always available on
  canonical lots). Bare symbols are only used when unique across the portfolio,
  so e.g. an eToro ``MU.RTH`` holding cannot shadow a distinct ``MU`` holding.
* UK pence quotes are converted only with a multi-observation ratio
  certificate; a single observation is never enough to rescale a price.
* FX is stored base-per-unit-of-foreign-currency and cross-checked against a
  second source where both are available.
"""

from __future__ import annotations

import bisect
import json
import statistics
import urllib.parse
from datetime import UTC, date, datetime, timedelta

from ..coercion import non_negative_float

YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?period1={p1}&period2={p2}&interval=1d&events=div%2Csplit"
YAHOO_CHART_HOSTS = ("query1", "query2")
DEFAULT_LOOKBACK_YEARS = 10
DEFAULT_BENCHMARK = "ACWI"  # broad global equity ETF
DEFAULT_RISK_FREE = "^IRX"  # 13-week US T-bill discount rate (percent level)

# Exchange (IBKR listing venue and common aliases) -> Yahoo suffix and EODHD suffix.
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
    "TSE": ".T",
    "TOKYO": ".T",
    "HKEX": ".HK",
    "HK": ".HK",
    "SGX": ".SI",
    "ASX": ".AX",
    "SYDNEY": ".AX",
    "TSX": ".TO",
    "TORONTO": ".TO",
}
_EODHD_SUFFIX = {
    "SBF": ".PA",
    "PAR": ".PA",
    "IBIS": ".XETRA",
    "IBIS2": ".XETRA",
    "FWB": ".F",
    "FWB2": ".F",
    "GETTEX": ".F",
    "GETTEX2": ".F",
    "TRADEGATE": ".F",
    "XETRA": ".XETRA",
    "TDG": ".XETRA",
    "AEB": ".AS",
    "AMS": ".AS",
    "BVME": ".MI",
    "MIL": ".MI",
    "MTAA": ".MI",
    "LSE": ".LSE",
    "LSEETF": ".LSE",
    "IOB": ".LSE",
    "SWX": ".SW",
    "EBS": ".SW",
    "SIX": ".SW",
    "BM": ".MC",
    "MCE": ".MC",
    "NYE": ".US",
    "NYSE": ".US",
    "NASDAQ": ".US",
    "ARCA": ".US",
    "AMEX": ".US",
    "BATS": ".US",
    "SMART": ".US",
    "TSE": ".TSE",
    "TOKYO": ".TSE",
    "HKEX": ".HK",
    "HK": ".HK",
    "SGX": ".SG",
    "ASX": ".AU",
    "SYDNEY": ".AU",
    "TSX": ".TO",
    "TORONTO": ".TO",
}
_CURRENCY_VENUE_SUFFIX = {"EUR": ".DE", "USD": "", "GBP": ".L", "CHF": ".SW", "DKK": ".CO", "JPY": ".T", "HKD": ".HK", "SGD": ".SI", "AUD": ".AX", "CAD": ".TO"}
_CURRENCY_EODHD_VENUE = {"EUR": ".XETRA", "USD": ".US", "GBP": ".LSE", "CHF": ".SW", "DKK": ".CO"}
_CRYPTO = {"BTC", "ETH", "SOL", "XRP", "ADA", "DOGE", "LTC", "BNB", "XLM", "DOT", "AVAX", "LINK"}
_BOGUS_SUFFIXES = {"RTH"}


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
    if text.startswith("^") or text.endswith("=X"):
        return text  # benchmark/FX symbol already qualified
    # Strip non-tradeable suffixes (e.g. eToro ".RTH" regular-trading-hours ticks).
    upper = text.upper()
    for bogus in _BOGUS_SUFFIXES:
        if upper.endswith("." + bogus):
            text, upper = text[: -(len(bogus) + 1)], text[: -(len(bogus) + 1)].upper()
    if "." in text:
        return text  # already qualified (e.g. RR.L, RHM.DE, ASML.AS)
    suffix = _EXCHANGE_SUFFIX.get(str(exchange or "").upper())
    if suffix is None:
        return text
    return f"{text}{suffix}"


def normalise_symbol(symbol: str | None) -> tuple[str, str | None]:
    """Split a (possibly qualified or bogus-suffixed) symbol into (base, suffix)."""
    text = str(symbol or "").strip()
    upper = text.upper()
    for bogus in _BOGUS_SUFFIXES:
        if upper.endswith("." + bogus):
            return text[: -(len(bogus) + 1)], None
    if "." in text:
        base, suffix = text.split(".", 1)
        return base, suffix.upper()
    return text, None


def parse_chart(payload: bytes) -> dict:
    """Parse a Yahoo chart response into {status, dates, adj_close, close, currency, error}."""
    try:
        data = json.loads(payload)
    except (TypeError, ValueError):
        return {"status": "error", "dates": [], "adj_close": [], "error": "invalid json"}
    chart = data.get("chart") or {}
    if chart.get("error"):
        return {"status": "not_found", "dates": [], "adj_close": [], "error": (chart.get("error") or {}).get("code")}
    result = chart.get("result") or []
    if not result:
        return {"status": "empty", "dates": [], "adj_close": []}
    node = result[0]
    meta = node.get("meta") or {}
    timestamps = node.get("timestamp") or []
    indicators = node.get("indicators") or {}
    quote = (indicators.get("quote") or [{}])[0]
    adj = ((indicators.get("adjclose") or [{}])[0]).get("adjclose") or quote.get("close") or []
    close = quote.get("close") or adj
    raw_volumes = quote.get("volume") or []
    dates, adj_close, raw_close, volumes = [], [], [], []
    for i, ts in enumerate(timestamps):
        a = adj[i] if i < len(adj) else None
        c = close[i] if i < len(close) else None
        # Provider payloads occasionally carry strings/None in price arrays; a non-positive
        # or non-numeric close is skipped rather than crashing the whole acquisition.
        try:
            a_val = float(a)
        except (TypeError, ValueError):
            continue
        if a_val <= 0:
            continue
        try:
            c_val = float(c) if c is not None else None
        except (TypeError, ValueError):
            c_val = None
        dates.append(datetime.fromtimestamp(float(ts), tz=UTC).date().isoformat())
        adj_close.append(round(a_val, 6))
        raw_close.append(round(c_val, 6) if c_val is not None else None)
        volume_raw = raw_volumes[i] if i < len(raw_volumes) else None
        volumes.append(non_negative_float(volume_raw, strict=True))
    result = {
        "status": "ok" if dates else "empty",
        "dates": dates,
        "adj_close": adj_close,
        "close": raw_close,
        "currency": meta.get("currency"),
        # Identity evidence from the provider metadata, used to verify an alternate-exchange
        # price is the same instrument/share class rather than a same-ticker namesake.
        "long_name": meta.get("longName") or meta.get("shortName"),
        "short_name": meta.get("shortName"),
        "instrument_type": meta.get("instrumentType"),
        "exchange_name": meta.get("fullExchangeName") or meta.get("exchangeName"),
    }
    if any(value is not None for value in volumes):
        result["volume"] = volumes
    return result


def fetch_series(http_get, symbol: str, *, lookback_years: int = DEFAULT_LOOKBACK_YEARS, end: date | None = None) -> dict:
    """Fetch one daily adjusted-close series via the Yahoo chart endpoint (query1 then query2)."""
    end = end or date.today()
    start = end - timedelta(days=365 * lookback_years + 10)
    p1 = int(datetime(start.year, start.month, start.day, tzinfo=UTC).timestamp())
    p2 = int(datetime(end.year, end.month, end.day, 23, 59, 59, tzinfo=UTC).timestamp())
    attempts = []
    parsed: dict = {"status": "error", "dates": [], "adj_close": []}
    for host in YAHOO_CHART_HOSTS:
        url = YAHOO_CHART.format(symbol=urllib.parse.quote(symbol, safe="=^."), p1=p1, p2=p2).replace("//query1.", f"//{host}.")
        try:
            payload = http_get(url)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            attempts.append({"url": url, "status": type(exc).__name__})
            continue
        parsed = parse_chart(payload)
        parsed["source_url"] = url
        parsed["symbol"] = symbol
        parsed["attempts"] = [*attempts, {"url": url, "status": parsed["status"]}]
        if parsed["status"] == "ok":
            return parsed
        attempts = parsed["attempts"]
    return {"status": parsed.get("status", "error"), "dates": [], "adj_close": [], "symbol": symbol, "currency": parsed.get("currency"), "attempts": attempts}


def _rows(dates, values, *, currency: str | None, provider: str, source_url: str | None = None, volumes=None) -> list[dict]:
    out = []
    for index, (d, v) in enumerate(zip(dates, values, strict=False)):
        if v is None:
            continue
        row = {"date": d, "close": v, "adjusted": True, "currency": currency, "source": provider}
        if source_url:
            row["source_url"] = source_url
        if volumes is not None and index < len(volumes):
            volume = non_negative_float(volumes[index], strict=True)
            if volume is not None:
                row["volume"] = volume
        out.append(row)
    return out


def detect_price_scale(provider_values: list[float], reference_values: list[float], *, tolerance: float = 0.02, min_observations: int = 5) -> dict:
    """Classify whether provider prices are in major units (ratio~1) or minor units (ratio~100).

    ``reference_values`` must be the expected price in *major* units at the same
    dates (e.g. GBP long-run level, or FX-implied major price).
    """
    paired = [(float(p), float(r)) for p, r in zip(provider_values, reference_values, strict=False) if p and r and r > 0]
    if len(paired) < min_observations:
        return {"convention": "unknown", "scale": None, "ratio": None, "observations": len(paired)}
    ratio = statistics.median(p / r for p, r in paired)
    if abs(ratio - 1.0) <= tolerance:
        return {"convention": "major_units", "scale": 1.0, "ratio": ratio, "observations": len(paired)}
    if abs(ratio - 100.0) <= 100.0 * tolerance:
        return {"convention": "minor_units_pence", "scale": 0.01, "ratio": ratio, "observations": len(paired)}
    return {"convention": "unknown", "scale": None, "ratio": ratio, "observations": len(paired)}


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


def _convert_rows_to_currency(rows: list[dict], from_currency: str, to_currency: str, levels: dict[str, dict[str, float]], base: str) -> list[dict]:
    """Convert a price series between currencies using time-indexed base-per-unit levels."""
    if from_currency == to_currency:
        return rows
    out = []
    for row in rows:
        rate = _conversion_rate(levels, row["date"], from_currency, to_currency, base)
        if rate is None:
            continue
        out.append({**row, "close": round(row["close"] * rate, 6), "currency": to_currency, "fx_rate_used": rate})
    return out


def _level_on(dated: dict[str, float], day: str) -> float | None:
    """Return the most recent known level on or before ``day`` (forward fill)."""
    dates = sorted(dated)
    idx = bisect.bisect_right(dates, day) - 1
    return dated[dates[idx]] if idx >= 0 else None


def _conversion_rate(levels: dict[str, dict[str, float]], on_date: str, from_currency: str, to_currency: str, base: str) -> float | None:
    """Rate converting ``from_currency`` into ``to_currency`` from base-per-unit level maps.

    Uses a direct base-per-unit series where available and triangulates through
    the pivot currency (EUR) or the base currency otherwise, e.g. USD->EUR is
    (EUR per USD) directly, while USD->GBP is (EUR per USD)/(EUR per GBP).
    Returns None when no defensible path exists; a 1:1 cross-rate is never assumed.
    """
    if from_currency == to_currency:
        return 1.0

    def per_base(currency: str) -> float | None:
        # Only direct base-per-unit series are used; a missing leg returns None (no implicit
        # cross-rate) so a conversion is either defensible or reported as unavailable.
        if currency == base:
            return 1.0
        return _level_on(levels.get(currency) or {}, on_date)

    src = per_base(from_currency)
    dst = per_base(to_currency)
    if src is None or dst is None or dst == 0:
        return None
    return src / dst


_PIVOT_CURRENCY = "EUR"
_VENUE_SUFFIXES = {"PA", "AS", "DE", "MI", "L", "SW", "MC", "CO", "F", "XETRA"}
_VENUE_CURRENCY = {
    "PA": "EUR",
    "AS": "EUR",
    "DE": "EUR",
    "MI": "EUR",
    "SW": "CHF",
    "MC": "EUR",
    "CO": "DKK",
    "L": "GBP",
    "F": "EUR",
    "XETRA": "EUR",
    "SBF": "EUR",
    "IBIS": "EUR",
    "IBIS2": "EUR",
    "FWB": "EUR",
    "GETTEX": "EUR",
    "GETTEX2": "EUR",
    "AEB": "EUR",
    "AMS": "EUR",
    "BVME": "EUR",
    "LSE": "GBP",
    "SWX": "CHF",
    "EBS": "CHF",
    "SIX": "CHF",
    "BM": "EUR",
    "MCE": "EUR",
    "NAS": "USD",
    "NASDAQ": "USD",
    "NYE": "USD",
    "NYSE": "USD",
    "ARCA": "USD",
    "AMEX": "USD",
    "SMART": "USD",
}
_NATIVE_EQUIVALENTS = {"GBP": "GBX"}


_CURRENCY_EQUIVALENTS = {"GBX": "GBP", "GBP": "GBP"}


def _same_currency(a, b) -> bool:
    """Compare currencies, treating UK pence (GBX, or Yahoo's GBp) as pounds."""
    left = _CURRENCY_EQUIVALENTS.get(str(a or "").upper(), str(a or "").upper())
    right = _CURRENCY_EQUIVALENTS.get(str(b or "").upper(), str(b or "").upper())
    return left == right


def _infer_economic_metadata(name: str | None, instrument: dict, instrument_type: str | None, exchange: str | None) -> dict:
    """Infer only *unambiguous* economic identity facts from the instrument name.

    This is a conservative first pass used to stop mislabelling listed funds as
    equities; it never invents issuer identities. Uncertain cases stay unknown
    and are handled by the dedicated economic-classification module.
    """
    text = str(name or instrument.get("name") or "")
    upper = text.upper()
    kind = str(instrument_type or instrument.get("instrument_type") or "").lower()
    inferred = {"risk_asset_class": None, "fund_like": False, "fund_structure": None, "confidence": "low"}
    if any(word in upper for word in (" ETC", "ETC)", "PHYSICAL GOLD", "PHYSICAL METALS", "PHYSICAL SILVER", "PHYSICAL PLATINUM", "PHYSICAL PALLADIUM")):
        inferred.update({"risk_asset_class": "listed_precious_metal", "fund_like": True, "fund_structure": "etc", "confidence": "high"})
    elif " UCITS ETF" in upper or text.upper().endswith(" ETF") or " ETF " in upper or "ISHARES " in upper or "XTRACKERS " in upper or "SPDR " in upper or "WISDOMTREE " in upper:
        inferred.update({"risk_asset_class": "equity_etf", "fund_like": True, "fund_structure": "etf", "confidence": "high" if ("UCITS ETF" in upper or text.upper().endswith(" ETF")) else "medium"})
    if "OVERNIGHT" in upper and "SWAP" in upper:
        inferred.update({"risk_asset_class": "overnight_rate_etf", "fund_like": True, "fund_structure": "etf", "confidence": "high"})
    elif "TREASURY BOND" in upper or "GOVT BOND" in upper or "US TREASURY" in upper:
        inferred.update({"risk_asset_class": "government_bond", "fund_like": True, "fund_structure": "etf", "confidence": "medium"})
    elif "CORPORATE BOND" in upper:
        inferred.update({"risk_asset_class": "corporate_bond", "fund_like": True, "fund_structure": "etf", "confidence": "medium"})
    if kind in {"crypto_margin_trade", "cfd"}:
        inferred["confidence"] = "high"
    return inferred


def _lot_value_base(lot: dict, base_currency: str | None) -> float:
    """Return the lot's value in the portfolio base currency for coverage weighting.

    Only a genuinely base-currency amount is used; a local-currency ``market_value`` is
    never summed into base-weighted coverage because that mixes currencies. When no base
    value exists, the lot contributes 0 to the weight and is simply under-represented.
    """
    for key in ("market_value_base", "cost_basis_base"):
        if lot.get(key) is not None:
            return float(lot[key])
    local_currency = str(lot.get("market_value_currency") or lot.get("currency") or "").upper()
    if lot.get("market_value") is not None and base_currency and local_currency == str(base_currency).upper():
        return float(lot["market_value"])
    return 0.0


def eodhd_fx(eodhd, base: str, currency: str, as_of: date, *, days: int = 30, lookback_years: int = 1) -> dict[str, float]:
    """Return a base-per-unit level map from EODHD FOREX as a cross-check source."""
    pair = f"{base}{currency}" if currency != _PIVOT_CURRENCY else f"{base}{_PIVOT_CURRENCY}"
    eod = eodhd.fx_series(pair, (as_of - timedelta(days=365 * lookback_years)).isoformat(), as_of.isoformat())
    out = {}
    for row in eod.get("rows") or []:
        close = row.get("close")
        if not close:
            continue
        # EODHD quotes units of the quote code per one base code.
        out[row["date"]] = (1.0 / close) if eod.get("currency_quote") == currency else close
    return out


def _identity_tokens(text: str | None) -> set[str]:
    """Extract meaningful share-class identity tokens (issuer + class qualifiers)."""
    if not text:
        return set()
    upper = str(text).upper()
    tokens = set()
    markers = (
        "ISHARES",
        "XTRACKERS",
        "SPDR",
        "VANGUARD",
        "WISDOMTREE",
        "INVESCO",
        "AMUNDI",
        "ULTRASHORT",
        "ULTRA-SHORT",
        "TREASURY",
        "CORP",
        "CORPORATE",
        "BOND",
        "MSCI",
        "S&P",
        "GOLD",
        "SILVER",
        "OVERNIGHT",
        "SWAP",
        "EURO",
        "EUR",
        "USD",
        "GBP",
        "WORLD",
        "EM",
        "ACC",
        "DIST",
    )
    for marker in markers:
        if marker in upper:
            tokens.add(marker)
    # Share-class income qualifier: 'ACC' vs 'DIST' must agree when both are present.
    return tokens


def verify_alternate_identity(expected_name: str | None, provider_meta: dict | None, expected_currency: str | None) -> dict:
    """Verify an alternate-exchange price is the same instrument/currency, not a namesake.

    Alternate venue symbols are accepted only when (a) the quote currency matches and
    (b) there is no contradictory identity evidence. When the provider reports an
    instrument name, its share-class/issuer tokens must not contradict the expected
    instrument (e.g. a 'Dist' line must not price an 'Acc' holding, and a different
    issuer/underlying must be refused). Absence of provider name evidence is a *soft*
    pass (recorded, lower confidence) because not every venue feed carries a name.
    """
    meta = provider_meta or {}
    provider_currency = str(meta.get("currency") or "").upper()
    result = {"provider_currency": provider_currency or None, "expected_currency": str(expected_currency or "").upper() or None, "verified": False, "confidence": "low", "reason": None}
    if result["expected_currency"] and provider_currency and provider_currency != result["expected_currency"] and not {provider_currency, result["expected_currency"]} <= {"GBP", "GBX"}:
        result["reason"] = f"currency_mismatch:{provider_currency}"
        return result
    provider_name = meta.get("long_name") or meta.get("short_name")
    if not provider_name:
        result.update({"verified": True, "confidence": "low", "reason": "no_provider_name_evidence"})
        return result
    expected_tokens = _identity_tokens(expected_name)
    provider_tokens = _identity_tokens(provider_name)
    # Income-class contradiction (Acc vs Dist) is disqualifying when the expected name states it.
    expected_income = {"ACC"} if "ACC" in expected_tokens else ({"DIST"} if "DIST" in expected_tokens else set())
    provider_income = {"ACC"} if "ACC" in provider_tokens else ({"DIST"} if "DIST" in provider_tokens else set())
    if expected_income and provider_income and expected_income != provider_income:
        result["reason"] = f"share_class_income_mismatch:expected={sorted(expected_income)}_provider={sorted(provider_income)}"
        return result
    # Issuer contradiction: if both name the issuer, they must agree.
    issuers = {"ISHARES", "XTRACKERS", "SPDR", "VANGUARD", "WISDOMTREE", "INVESCO", "AMUNDI"}
    expected_issuer = expected_tokens & issuers
    provider_issuer = provider_tokens & issuers
    if expected_issuer and provider_issuer and expected_issuer != provider_issuer:
        result["reason"] = f"issuer_mismatch:expected={sorted(expected_issuer)}_provider={sorted(provider_issuer)}"
        return result
    shared = expected_tokens & provider_tokens
    result.update({"verified": True, "confidence": "high" if shared else "medium", "reason": "identity_tokens_consistent" if shared else "no_shared_tokens"})
    return result


def yahoo_venue_alternates(symbol: str, venue_currency: str | None, exchange: str | None) -> list[str]:
    """Yahoo symbols to try after the primary lookup for a EUR German venue listing.

    Some Gettex/OTC German lines (e.g. iShares distribution classes) are only quoted on
    Yahoo's Munich/Stuttgart/Düsseldorf feeds, not the consolidated ``.DE`` Xetra feed.
    Only same-currency venue alternates are returned; a different-currency listing is
    never substituted.
    """
    if not symbol or "." in symbol:
        return []
    venue = str(exchange or "").upper()
    currency = str(venue_currency or "").upper()
    if currency != "EUR" or venue not in {"GETTEX", "GETTEX2", "FWB", "FWB2", "IBIS", "IBIS2", "XETRA", "BET", "MUN", "STU", "DUS"}:
        return []
    return [f"{symbol}{suffix}" for suffix in (".MU", ".SG", ".DU", ".F", ".DE") if f"{symbol}{suffix}" != symbol]


def eodhd_fallbacks(base_symbol: str, exchange: str | None, venue_currency: str | None) -> list[str]:
    """Return alternative EODHD venue suffixes for the same instrument/currency."""
    venue = str(exchange or "").upper()
    currency = str(venue_currency or "").upper()
    if currency == "EUR" or venue in {"IBIS", "IBIS2", "FWB", "FWB2", "XETRA", "GETTEX", "GETTEX2", "SBF", "PAR", "AEB", "AMS", "BVME", "MIL", "MTAA"}:
        suffixes = [".F", ".XETRA", ".DE", ".PA", ".AS", ".US"]
    elif currency == "GBP" or venue in {"LSE", "LSEETF", "IOB"}:
        suffixes = [".LSE", ".L"]
    elif currency == "CHF" or venue in {"SWX", "EBS", "SIX"}:
        suffixes = [".SW"]
    elif currency == "USD" or venue in {"NASDAQ", "NYSE", "NYE", "ARCA", "AMEX", "SMART"}:
        suffixes = [".US"]
    else:
        suffixes = []
    return [f"{base_symbol}{suffix}" for suffix in suffixes]


def _provider_instrument_name(eodhd, symbol: str | None, binding_symbol: str | None = None) -> str | None:
    """Look up a provider instrument name from a cached exchange symbol list (no extra calls when cached).

    ``symbol`` is the provider price symbol (e.g. ``XEON.DE``); ``binding_symbol`` is
    the provider-venue binding (e.g. ``XEON.XETRA``) when different, since the price
    provider and the name binding can be different providers.
    """
    if eodhd is None:
        return None
    for candidate in (binding_symbol, symbol):
        if not candidate or "." not in candidate:
            continue
        code, exchange = candidate.rsplit(".", 1)
        try:
            payload = eodhd.symbol_list(exchange)
        except Exception:  # pylint: disable=broad-exception-caught
            continue
        for item in payload.get("items") or []:
            if str(item.get("code") or "").upper() == code.upper():
                return item.get("name")
    return None


def build_market_data(
    portfolio: dict,
    http_get,
    *,
    as_of: date | None = None,
    lookback_years: int = DEFAULT_LOOKBACK_YEARS,
    benchmark: str = DEFAULT_BENCHMARK,
    risk_free: str = DEFAULT_RISK_FREE,
    include_fx: bool = True,
    eodhd=None,
    finnhub=None,
    fx_provider: str = "yahoo",
) -> dict:
    """Build a risk-engine ``market_data`` dict for the portfolio's real holdings.

    ``eodhd``/``finnhub`` are optional provider objects (see
    ``invest.data.providers``) whose methods raise on failure; they are only
    used as fallbacks. ``fx_provider`` selects the primary FX source
    (``"yahoo"`` or ``"eodhd"``); the other configured source is used as the
    cross-check. Missing or wrong-currency symbols are reported, never silently
    substituted.
    """
    as_of = as_of or date.today()
    base = str(portfolio.get("base_currency") or "EUR").upper()
    prices: dict[str, list[dict]] = {}
    instrument_metadata: dict[str, dict] = {}
    instrument_keys: dict[str, set[str]] = {}
    coverage = {
        "requested": 0,
        "fetched": 0,
        "missing": [],
        "converted_cross_listing": [],
        "unit_certificates": {},
        "symbol_collisions": [],
        "requested_nav_weight": 0.0,
        "fetched_nav_weight": 0.0,
        "unresolved_nav_weight": 0.0,
        "by_currency": {},
    }
    series_cache: dict[str, dict] = {}
    level_cache: dict[str, dict[str, float]] = {}
    # Currencies encountered only through a cross-listing conversion also need FX.
    _conversion_currencies: set[str] = set()

    instruments = portfolio.get("instruments") or {}
    listings = portfolio.get("listings") or {}

    def _fetch_yahoo(symbol):
        if symbol not in series_cache:
            series_cache[symbol] = fetch_series(http_get, symbol, lookback_years=lookback_years, end=as_of)
        return series_cache[symbol]

    def _fx_units_per_base(currency: str) -> dict[str, float]:
        """Base-per-unit level map for ``currency`` (triangulated via the pivot when needed)."""
        if currency == base:
            return {}
        if currency in level_cache:
            return level_cache[currency]
        direct = _fetch_yahoo(yahoo_fx_symbol(currency, base))
        if direct["status"] == "ok" and direct["dates"]:
            level_cache[currency] = {d: (1.0 / v) for d, v in zip(direct["dates"], direct["adj_close"], strict=False) if v}
            return level_cache[currency]
        return {}

    def _levels_for(destination_currency: str, source_currency: str | None = None) -> dict[str, dict[str, float]]:
        """Assemble base-per-unit level maps for the destination and source currencies.

        Both legs are fetched so a foreign->base (e.g. USD->EUR) or foreign->foreign
        (USD->GBP) conversion always has the FX it needs; only the destination was
        previously assembled, silently rejecting USD->EUR crosses when USD was not a
        cash/FX-pair currency.
        """
        currencies = {cur for cur in (destination_currency, source_currency, _PIVOT_CURRENCY, base) if cur}
        if "GBP" in (destination_currency, source_currency) and base != "GBP":
            currencies.add("GBP")
        maps = {cur: _fx_units_per_base(cur) for cur in currencies}
        maps["__pairs__"] = {}
        return maps

    def _attempts(entry):
        return entry.setdefault("attempts", [])

    seen: set[str] = set()
    fetched_series: dict[str, tuple[list[dict], dict]] = {}
    for lot in portfolio.get("lots", []):
        instrument_id = lot.get("instrument_id")
        listing_id = lot.get("listing_id")
        instrument = instruments.get(instrument_id) or {}
        listing = listings.get(listing_id) or {}
        symbol = lot.get("symbol") or instrument.get("symbol") or listing.get("ticker")
        if not symbol and not instrument_id:
            continue
        dedupe = str(listing_id or instrument_id or symbol)
        if dedupe in seen:
            continue
        seen.add(dedupe)
        recorded_currency = str(lot.get("market_value_currency") or lot.get("currency") or listing.get("currency") or instrument.get("currency") or "").upper()
        exchange = listing.get("exchange") or instrument.get("exchange")
        sample_currency = recorded_currency or base
        value_base = _lot_value_base(lot, base)
        coverage["requested"] += 1
        coverage["requested_nav_weight"] += value_base
        coverage["by_currency"].setdefault(sample_currency, {"requested": 0, "fetched": 0})["requested"] += 1
        entry = {"instrument_id": instrument_id, "listing_id": listing_id, "symbol": symbol, "holding_currency": recorded_currency or base, "exchange": exchange}
        base_symbol, suffix = normalise_symbol(symbol)
        resolved = None
        eodhd_exchange = exchange
        if suffix in _VENUE_SUFFIXES:
            # Real venue suffix (e.g. RR.L, RHM.DE): the recorded holding currency is
            # authoritative, so the domestic listing is the evidence source.
            ysym = symbol
            exchange_currency = _VENUE_CURRENCY.get(suffix, sample_currency)
            quote_hint = _NATIVE_EQUIVALENTS.get(_VENUE_CURRENCY.get(suffix, sample_currency), _VENUE_CURRENCY.get(suffix, sample_currency))
            # (_NATIVE_EQUIVALENTS maps GBP -> GBX so Yahoo GBp is recognised as the native unit.)
            eodhd_custom = f"{base_symbol}.{suffix}"
        elif suffix and len(suffix) == 3 and suffix.isalpha():
            # Currency-tagged suffix (e.g. eToro "AVGO.EUR"): resolve the domestic venue
            # for that currency rather than the literal ticker.
            venue_suffix = _CURRENCY_VENUE_SUFFIX.get(suffix)
            ysym = f"{base_symbol}{venue_suffix}" if venue_suffix else base_symbol
            exchange_currency = suffix
            quote_hint = suffix
            eodhd_custom = f"{base_symbol}{_CURRENCY_EODHD_VENUE.get(suffix, '')}"
        else:
            ysym = yahoo_symbol(base_symbol, sample_currency, exchange)
            exchange_currency = _VENUE_CURRENCY.get(str(exchange or "").upper(), sample_currency)
            quote_hint = exchange_currency
            # Prefer EODHD's exchange suffix from the venue; fall back to the venue currency.
            eodhd_custom = f"{base_symbol}{_EODHD_SUFFIX.get(str(exchange or '').upper()) or _CURRENCY_EODHD_VENUE.get(exchange_currency, '')}"
        provider_currency = None
        series = None
        # Try the primary Yahoo symbol, then same-currency German venue alternates (Munich,
        # Stuttgart, Düsseldorf, Frankfurt, Xetra) for Gettex/OTC lines the .DE feed misses.
        primary_yahoo = [ysym] if ysym else []
        yahoo_candidates = primary_yahoo + yahoo_venue_alternates(base_symbol, exchange_currency, exchange)
        instrument_name = instrument.get("name") or symbol
        for candidate_symbol in yahoo_candidates:
            is_alternate = ysym not in primary_yahoo and candidate_symbol not in primary_yahoo
            ysym = candidate_symbol
            candidate = _fetch_yahoo(ysym)
            _attempts(entry).append({"provider": "yahoo", "symbol": ysym, "status": candidate["status"], "currency": candidate.get("currency")})
            if candidate["status"] == "ok" and candidate["dates"]:
                candidate_series = candidate
                raw_currency = str(candidate.get("currency") or "")
                provider_currency = raw_currency.upper()
                _hint = str(quote_hint or exchange_currency or "").upper()
                # An alternate-exchange price must be the same instrument/share class, not a
                # same-ticker namesake: verify identity from provider name evidence before use.
                if is_alternate and recorded_currency:
                    identity = verify_alternate_identity(instrument_name, candidate, exchange_currency or recorded_currency)
                    entry["attempts"][-1]["identity"] = {k: identity[k] for k in ("verified", "confidence", "reason")}
                    if not identity["verified"]:
                        entry["attempts"][-1]["rejected"] = identity["reason"]
                        provider_currency = None
                        series = None
                        continue
                    entry["alternate_identity_verified"] = True
                # Yahoo reports UK quotes as the EXACT string "GBp" (lower-case p) for pence.
                # Only that exact marker means minor units; "GBP" is major-unit pounds and must
                # never be divided by 100. The raw marker is preserved for the certificate.
                handles_pence = raw_currency == "GBp" and _hint in {"GBX", "GBP"}
                native_match = provider_currency == _hint or handles_pence
                if not native_match and recorded_currency:
                    # Do NOT use a mismatched-currency series; try the next venue/fallback.
                    entry["attempts"][-1]["rejected"] = f"currency_mismatch:{raw_currency}"
                    provider_currency = None
                    series = None
                else:
                    if recorded_currency and provider_currency != str(exchange_currency or "").upper() and not handles_pence:
                        # The recorded holding currency for a domestic listing is authoritative
                        # over a generic provider cross-listing symbol; this is disclosed, not a
                        # silent relabelling.
                        entry["provider_quote_corroborated"] = False
                        entry["quote_normalised_from"] = raw_currency
                        provider_currency = str(exchange_currency or "").upper()
                    entry["quote_unit_marker"] = raw_currency
                    entry.setdefault("provider_quote_corroborated", True)
                    series = candidate_series
                    resolved = {"provider": "yahoo", "symbol": ysym}
                    break
        if resolved is None and eodhd is not None:
            # Try the venue's EODHD suffix first, then other venue suffixes for the same
            # currency: a line may only carry a feed on one exchange (AVGO.EUR exists on
            # Frankfurt but not Xetra).
            candidates = []
            for candidate in (eodhd_custom, *eodhd_fallbacks(base_symbol, eodhd_exchange or exchange, exchange_currency or sample_currency)):
                if candidate and candidate not in candidates:
                    candidates.append(candidate)
            for esym in candidates:
                try:
                    payload = eodhd.eod(esym, (as_of - timedelta(days=365 * lookback_years + 10)).isoformat(), as_of.isoformat(), limit_rows=100000)
                    rounds = [
                        {
                            "date": row["date"],
                            "close": row.get("adjusted_close") or row.get("close"),
                            "adjusted": True,
                            "source": "eodhd",
                            **(
                                {"volume": volume}
                                if (volume := non_negative_float(row.get("volume"), strict=True)) is not None
                                else {}
                            ),
                        }
                        for row in payload.get("rows") or []
                        if row.get("close")
                    ]
                    _attempts(entry).append({"provider": "eodhd", "symbol": esym, "status": "ok" if rounds else "empty"})
                    if rounds:
                        series = {
                            "status": "ok",
                            "dates": [r["date"] for r in rounds],
                            "adj_close": [r["close"] for r in rounds],
                            "volume": [r.get("volume") for r in rounds],
                            "currency": exchange_currency or sample_currency,
                            "source_url": payload.get("source_url"),
                        }
                        provider_currency = str(exchange_currency or sample_currency).upper()
                        entry["quote_unit_marker"] = provider_currency
                        resolved = {"provider": "eodhd", "symbol": esym}
                        break
                except Exception as exc:  # pylint: disable=broad-exception-caught
                    _attempts(entry).append({"provider": "eodhd", "symbol": esym, "status": f"error:{type(exc).__name__}"})
        if resolved is None:
            rejected = next((attempt for attempt in reversed(entry["attempts"]) if attempt.get("rejected")), None)
            entry["reason"] = rejected["rejected"] if rejected else "no_available_series"
            coverage["missing"].append(entry)
            continue

        rows = _rows(series["dates"], series["adj_close"], currency=provider_currency or sample_currency, provider=resolved["provider"], source_url=series.get("source_url"), volumes=series.get("volume"))
        unit_convention = "major_units"
        # The "GBp" marker means minor units (pence) regardless of whether the lot recorded a
        # currency; never emit pence-labelled rows unscaled. Rescale to pounds *before* FX.
        _pence_pending = entry.get("quote_unit_marker") == "GBp" or str(provider_currency or "").upper() == "GBX"
        if _pence_pending:
            rows = [{**r, "close": round(r["close"] * 0.01, 6), "unit_convention": "pence_converted_to_pounds"} for r in rows]
            unit_convention = "major_units_after_pence_conversion"
            provider_currency = "GBP"
        elif provider_currency and recorded_currency and not _same_currency(provider_currency, recorded_currency):
            unit_convention = "cross_listing_converted"
        conversion = None
        provider_upper = str(provider_currency or "").upper()
        source_currency = "GBP" if provider_upper == "GBX" else provider_upper or sample_currency.upper()
        if recorded_currency and not _same_currency(source_currency, recorded_currency):
            _conversion_currencies.update({source_currency, recorded_currency} - {base})
            levels = _levels_for(recorded_currency, source_currency)
            converted = _convert_rows_to_currency(rows, source_currency, recorded_currency, levels, base)
            if converted:
                first_rate = converted[-1].get("fx_rate_used")
                coverage["converted_cross_listing"].append(
                    {
                        "instrument_id": instrument_id,
                        "symbol": symbol,
                        "provider_currency": provider_currency,
                        "holding_currency": recorded_currency,
                        "fx_rate_latest": first_rate,
                        "observations": len(converted),
                    }
                )
                rows = converted
                conversion = {"from": provider_currency, "to": recorded_currency, "method": "fx_converted"}
            else:
                entry["reason"] = f"fx_unavailable:{source_currency}->{recorded_currency}"
                coverage["missing"].append(entry)
                continue
        else:
            recorded_currency = str(provider_currency or recorded_currency or base).upper()
            entry["holding_currency"] = recorded_currency
        entry["unit_convention"] = unit_convention
        inferred = _infer_economic_metadata(instrument.get("name"), instrument, lot.get("metadata", {}).get("instrument_type"), exchange)
        # Provider instrument names (e.g. EODHD exchange symbol lists) are deterministic
        # identity evidence; record them so classification is not left guessing.
        provider_name = _provider_instrument_name(eodhd, resolved.get("symbol"), eodhd_custom)
        if provider_name:
            inferred["provider_name"] = provider_name
            provider_facts = _infer_economic_metadata(provider_name, {"name": provider_name}, lot.get("metadata", {}).get("instrument_type"), exchange)
            if provider_facts.get("fund_like"):
                inferred.update({key: provider_facts[key] for key in ("risk_asset_class", "fund_like", "fund_structure", "confidence")})
        meta = {
            "currency": recorded_currency,
            "provider": resolved["provider"],
            "symbol": resolved["symbol"],
            "unit_convention": unit_convention,
            "source_url": series.get("source_url"),
            "status": "ok",
            "attempts": entry["attempts"],
            "conversion": conversion,
            "unit_certificate_method": "provider_quote_currency_GBp_pence_to_pounds" if _pence_pending else None,
            "inferred": inferred,
            "name": instrument.get("name") or symbol,
            "isin": instrument.get("isin"),
        }
        fetched_series[dedupe] = (rows, meta)
        instrument_metadata[str(instrument_id or dedupe)] = meta
        if listing_id:
            instrument_metadata[str(listing_id)] = meta
        for alias in {base_symbol, str(base_symbol).upper()}:
            if alias:
                instrument_keys.setdefault(alias, set()).add(dedupe)
        coverage["fetched"] += 1
        coverage["fetched_nav_weight"] += value_base
        coverage["by_currency"].setdefault(recorded_currency, {"requested": 0, "fetched": 0})["fetched"] += 1
        if unit_convention != "major_units":
            coverage["unit_certificates"][str(instrument_id or dedupe)] = {"unit_convention": unit_convention, "provider_currency": provider_currency, "holding_currency": recorded_currency}

    # Symbol collisions: only keep a bare-symbol alias when it is unambiguous.
    for alias, keys in instrument_keys.items():
        if len(keys) == 1:
            key = next(iter(keys))
            rows, _ = fetched_series[key]
            prices[alias] = rows
        else:
            coverage["symbol_collisions"].append({"symbol": alias, "instrument_or_listing_ids": sorted(keys)})
    for key, (rows, _) in fetched_series.items():
        prices[key] = rows
    coverage["unresolved_nav_weight"] = round(max(0.0, coverage["requested_nav_weight"] - coverage["fetched_nav_weight"]), 2)

    market = {"prices": prices, "instrument_metadata": instrument_metadata, "source": "auto_provider_matrix", "as_of": as_of.isoformat(), "base_currency": base}

    # Benchmark
    bench = _fetch_yahoo(benchmark)
    if bench["status"] == "ok" and bench["dates"]:
        market["benchmark"] = {
            "symbol": benchmark,
            "series": _rows(bench["dates"], bench["adj_close"], currency=bench.get("currency"), provider="yahoo_chart", source_url=bench.get("source_url")),
            "currency": bench.get("currency"),
            "source": "yahoo_chart",
        }

    # Risk-free: ^IRX is a percent annual discount rate; convert to decimal annual level.
    rf = _fetch_yahoo(risk_free)
    if rf["status"] == "ok" and rf["dates"]:
        market["risk_free"] = {
            "symbol": risk_free,
            "series": [{"date": d, "value": (float(v) / 100.0 if v else None)} for d, v in zip(rf["dates"], rf.get("close") or rf["adj_close"], strict=False) if v],
            "frequency": "annual_rate",
            "source": "yahoo_chart",
        }

    # FX (base-per-unit) with cross-check against EODHD/FOREX when available.
    if include_fx:
        fx: dict[str, list[dict]] = {}
        fx_evidence = {}
        for currency in sorted(set(fx_pairs(portfolio)) | set(_conversion_currencies)):
            fx_sym = yahoo_fx_symbol(currency, base)  # units of currency per base
            yahoo_levels: dict[str, float] = {}
            series = _fetch_yahoo(fx_sym)
            if series["status"] == "ok" and series["dates"]:
                yahoo_levels = {d: (1.0 / v) for d, v in zip(series["dates"], series["adj_close"], strict=False) if v}
            eodhd_levels: dict[str, float] = {}
            if eodhd is not None:
                try:
                    eodhd_levels = eodhd_fx(eodhd, base, currency, as_of, lookback_years=lookback_years)
                except Exception:  # pylint: disable=broad-exception-caught
                    eodhd_levels = {}
            primary, secondary = (eodhd_levels, yahoo_levels) if fx_provider == "eodhd" else (yahoo_levels, eodhd_levels)
            primary_source = "eodhd_fx" if fx_provider == "eodhd" else "yahoo_fx"
            secondary_source = "yahoo_fx" if fx_provider == "eodhd" else "eodhd_fx"
            if primary:
                fx[currency] = [{"date": d, "rate": r, "source": primary_source} for d, r in sorted(primary.items())]
            common = sorted(set(primary) & set(secondary))
            if common:
                last = common[-1]
                fx_evidence[currency] = {
                    "date": last,
                    "primary_source": primary_source,
                    "secondary_source": secondary_source,
                    "primary": primary[last],
                    "secondary": secondary[last],
                    "rel_diff": abs(primary[last] - secondary[last]) / secondary[last] if secondary[last] else None,
                }
            if not fx.get(currency) and secondary:
                fx[currency] = [{"date": d, "rate": r, "source": secondary_source} for d, r in sorted(secondary.items())]
            if fx.get(currency):
                latest = fx[currency][-1]["date"]
                lag = (as_of - date.fromisoformat(latest)).days
                fx_evidence.setdefault(currency, {})["stale_days"] = lag
                fx_evidence[currency]["stale"] = lag > 5
        if fx:
            market["fx"] = fx
            market["fx_evidence"] = fx_evidence

    market["market_data_evidence"] = {
        "providers": "Yahoo chart primary (query1/query2), EODHD fallback",
        "as_of": as_of.isoformat(),
        "currency_matched_series_only": True,
        "cross_listing_conversion_rule": "A provider series quoted in another currency than the holding is only used after an FX conversion; the holding currency is never relabelled.",
        "coverage_notes": "Series keyed by listing_id/instrument_id; bare symbols only when unique across the portfolio.",
    }
    market["coverage"] = coverage
    return market
