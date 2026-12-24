"""Provider venue mappings and evidence-based equity benchmark selection.

Revenue exposure is more informative than listing geography: a US ADR can
therefore use a European home-market benchmark. Symbols are Yahoo chart symbols;
EODHD index symbols are provider-specific and should be verified against its feed.
"""

VENUES = {
    "NYSE": ("", ".US", "USD", "SPY"),
    "NYE": ("", ".US", "USD", "SPY"),
    "NASDAQ": ("", ".US", "USD", "SPY"),
    "AMEX": ("", ".US", "USD", "SPY"),
    "ARCA": ("", ".US", "USD", "SPY"),
    "BATS": ("", ".US", "USD", "SPY"),
    "XETRA": (".DE", ".XETRA", "EUR", "^STOXX50E"),
    "IBIS": (".DE", ".XETRA", "EUR", "^STOXX50E"),
    "PAR": (".PA", ".PA", "EUR", "^STOXX50E"),
    "MIL": (".MI", ".MI", "EUR", "^STOXX50E"),
    "LSE": (".L", ".LSE", "GBP", "^FTSE"),
    "SWX": (".SW", ".SW", "CHF", "^SSMI"),
    "BM": (".MC", ".MC", "EUR", "^STOXX50E"),
    "TSE": (".T", ".TSE", "JPY", "^TPX"),
    "TOKYO": (".T", ".TSE", "JPY", "^TPX"),
    "HKEX": (".HK", ".HK", "HKD", "^HSI"),
    "HK": (".HK", ".HK", "HKD", "^HSI"),
    "SGX": (".SI", ".SG", "SGD", "^STI"),
    "ASX": (".AX", ".AU", "AUD", "^AXJO"),
    "SYDNEY": (".AX", ".AU", "AUD", "^AXJO"),
    "TSX": (".TO", ".TO", "CAD", "^GSPTSE"),
    "TORONTO": (".TO", ".TO", "CAD", "^GSPTSE"),
}

BENCHMARKS = {
    "SPY": ("USD", "SPY.US"),
    "^STOXX50E": ("EUR", "STOXX50E.INDX"),
    "^TPX": ("JPY", "TOPIX.INDX"),
    "^AXJO": ("AUD", "AXJO.INDX"),
    "^HSI": ("HKD", "HSI.INDX"),
    "^STI": ("SGD", "STI.INDX"),
    "^GSPTSE": ("CAD", "GSPTSE.INDX"),
    "^FTSE": ("GBP", "FTSE.INDX"),
    "^SSMI": ("CHF", "SSMI.INDX"),
}
_COUNTRIES = {
    "us": "SPY",
    "usa": "SPY",
    "united states": "SPY",
    "japan": "^TPX",
    "jp": "^TPX",
    "australia": "^AXJO",
    "au": "^AXJO",
    "canada": "^GSPTSE",
    "ca": "^GSPTSE",
    "hong kong": "^HSI",
    "singapore": "^STI",
    "united kingdom": "^FTSE",
    "uk": "^FTSE",
    "switzerland": "^SSMI",
    **{country: "^STOXX50E" for country in ("europe", "eurozone", "germany", "france", "italy", "spain", "netherlands", "belgium", "austria", "finland", "ireland", "portugal")},
}


def venue_symbol(ticker: str, listing_venue: str | None, *, provider: str = "yahoo") -> str:
    """Qualify an unqualified ticker; unknown venues retain the historic US fallback."""
    ticker = ticker.upper()
    if "." in ticker or ticker.startswith("^"):
        return ticker
    venue = VENUES.get(str(listing_venue or "").upper())
    suffix = (venue[0] if provider == "yahoo" else venue[1]) if venue else ("" if provider == "yahoo" else ".US")
    return ticker + suffix


def resolve_benchmark(*, listing_venue, trading_currency, return_currency, economic_exposure: dict | None, liquidity=None, data_quality=None, history_overlap=None) -> dict:
    """Select a benchmark, preferring majority revenue exposure over listing location.

    Exposure is a mapping of country/region names to nonnegative revenue weights;
    weights may be fractions or percentages. Quality inputs may map symbols to
    booleans or scores in [0, 1]; values below 0.5 disqualify a candidate.
    """
    totals = {}
    total = 0.0
    for country, weight in (economic_exposure or {}).items():
        if isinstance(weight, (int, float)) and weight > 0:
            total += weight
            symbol = _COUNTRIES.get(str(country).strip().lower())
            if symbol:
                totals[symbol] = totals.get(symbol, 0.0) + weight
    venue = VENUES.get(str(listing_venue or "").upper())
    if totals and max(totals.values()) > total / 2:
        symbol = max(totals, key=totals.get)
        rationale = f"Majority revenue exposure selects {symbol}, independently of listing venue {listing_venue or 'unknown'}."
    elif not economic_exposure and venue and (not trading_currency or str(trading_currency).upper() == venue[2]):
        symbol = venue[3]
        rationale = f"No revenue exposure supplied; venue {listing_venue} and trading currency support {symbol}."
    else:
        return {"benchmark_symbol": "SPY", "rationale": "Insufficient evidence for a regional benchmark.", "fallback": True, "warnings": ["benchmark_fallback:insufficient_evidence_using_SPY"]}
    for name, evidence in (("liquidity", liquidity), ("data_quality", data_quality), ("history_overlap", history_overlap)):
        value = evidence.get(symbol) if isinstance(evidence, dict) else evidence
        if value is not None and (value is False or (isinstance(value, (int, float)) and value < 0.5)):
            return {"benchmark_symbol": "SPY", "rationale": f"{symbol} rejected for insufficient {name}.", "fallback": True, "warnings": [f"benchmark_fallback:insufficient_{name}:using_SPY"]}
    if return_currency:
        rationale += f" Returns are measured in {str(return_currency).upper()} when FX is available."
    return {"benchmark_symbol": symbol, "rationale": rationale, "fallback": False, "warnings": []}


def translate_beta_prices(
    stock: dict,
    benchmark: dict,
    *,
    stock_currency: str | None,
    benchmark_currency: str | None,
    return_currency: str | None,
    fx_series: dict | None = None,
) -> tuple[dict, dict, list[str]]:
    """Translate both price series to return currency using return-currency per unit rates.

    FX may be a date->rate map for a single foreign leg, or a currency->date->rate
    map for two foreign legs. Only exact overlapping dates are used. When the stock
    and benchmark currencies differ and FX is unavailable, empty series are returned
    (with a warning) so a mixed-currency beta is never computed; callers treat the
    empty result as an unusable candidate.
    """
    stock_currency = str(stock_currency or "").upper()
    benchmark_currency = str(benchmark_currency or "").upper()
    target = str(return_currency or stock_currency).upper()
    if not stock_currency or not benchmark_currency or not target:
        # Unknown currencies: never silently mix; return empty so beta is not computed.
        return {}, {}, ["beta_fx_unknown_currency:unusable_candidate"]
    legs = {c for c in (stock_currency, benchmark_currency) if c != target}
    if not legs:
        return stock, benchmark, []
    fx = fx_series or {}
    maps = {c: (fx.get(c) if isinstance(fx.get(c), dict) else fx if len(legs) == 1 else {}) for c in legs}
    if any(not maps[c] for c in legs):
        # Currencies differ and FX is unavailable: a raw-series beta would mix
        # currencies. Return empty series so the candidate is marked unusable
        # (insufficient aligned observations) rather than contaminating WACC.
        return {}, {}, [f"beta_fx_unavailable:mixed_currency_beta_suppressed:{stock_currency}/{benchmark_currency}->{target}"]
    dates = set(stock) & set(benchmark)
    for c in legs:
        dates &= {date for date, rate in maps[c].items() if isinstance(rate, (int, float)) and rate > 0}
    if len(dates) < 2:
        return {}, {}, [f"beta_fx_unavailable:no_aligned_rates:{stock_currency}/{benchmark_currency}->{target}"]
    return (
        {d: stock[d] * (maps[stock_currency][d] if stock_currency != target else 1) for d in dates},
        {d: benchmark[d] * (maps[benchmark_currency][d] if benchmark_currency != target else 1) for d in dates},
        [],
    )
