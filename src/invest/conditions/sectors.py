"""Sector cycle analysis separating market pricing from operating activity."""

from datetime import date, datetime

from ..artifacts import iso_utc
from .model import (
    average,
    classify_operating_cycle,
    drawdown_from_peak,
    moving_average,
    percentile_rank,
    realized_volatility,
    trailing_return,
)
from .series import eur_adjusted_returns, rows_available_as_of, summarize_series, yoy_series

SERIES_INDICATOR_META = {
    "PPIACO": ("Producer price changes affect materials pricing and demand", "United States", "price_proxy"),
    "IPG331S": ("Primary metals production volume", "United States", "production_activity"),
    "CES5051700001": ("Telecommunications employment activity", "United States", "employment_proxy"),
    "CES5051100001": ("Publishing industries employment activity", "United States", "employment_proxy"),
    "DCOILWTICO": (
        "WTI crude price affects energy revenue/cost environment",
        "United States / global benchmark",
        "market_price_proxy",
    ),
    "DHHNGSP": ("Henry Hub gas price affects energy revenue/cost environment", "United States", "market_price_proxy"),
    "T10Y2Y": ("Yield curve slope affects bank net interest margin and credit cycle", "United States", "rates_proxy"),
    "DRTSCILM": (
        "Banks tightening C&I standards indicates credit supply conditions",
        "United States",
        "lending_survey",
    ),
    "BAMLH0A0HYM2": ("High-yield spread reflects corporate credit conditions", "United States", "credit_spread"),
    "INDPRO": ("Industrial production volume", "United States", "production_activity"),
    "AMTMNO": ("Manufacturers' new orders demand signal", "United States", "orders_activity"),
    "IPG3344S": ("Semiconductor industrial production volume", "United States", "production_activity"),
    "IPG311S": ("Food manufacturing production volume", "United States", "production_activity"),
    "RSXFS": ("Retail trade sales demand", "United States", "demand_proxy"),
    "HOUST": ("Housing starts construction activity", "United States", "construction_activity"),
    "MORTGAGE30US": ("Mortgage rate affects housing affordability (inverted)", "United States", "rates_proxy"),
    "IPG2211S": ("Electric power production volume", "United States", "production_activity"),
    "CES4422000001": ("Utilities employment activity", "United States", "employment_proxy"),
    "IPG3254S": ("Pharmaceutical production volume", "United States", "production_activity"),
    "CES6562000101": ("Health care employment activity", "United States", "employment_proxy"),
    "PCEC96": ("Real consumer spending demand", "United States", "demand_activity"),
}

SECTOR_PROXIES = [
    ("XLB.US", "XLB", "Materials", "materials"),
    ("XLC.US", "XLC", "Communication Services", "communication_services"),
    ("XLE.US", "XLE", "Energy", "energy"),
    ("XLF.US", "XLF", "Financials", "financials"),
    ("XLI.US", "XLI", "Industrials", "industrials"),
    ("XLK.US", "XLK", "Information Technology", "information_technology"),
    ("XLP.US", "XLP", "Consumer Staples", "consumer_staples"),
    ("XLRE.US", "XLRE", "Real Estate", "real_estate"),
    ("XLU.US", "XLU", "Utilities", "utilities"),
    ("XLV.US", "XLV", "Health Care", "health_care"),
    ("XLY.US", "XLY", "Consumer Discretionary", "consumer_discretionary"),
]

SECTOR_OPERATING_SERIES = {
    "materials": [
        ("PPIACO", "yoy", 1, "All commodities PPI"),
        ("IPG331S", "yoy", 1, "Primary metals industrial production"),
    ],
    "communication_services": [
        ("CES5051700001", "yoy", 1, "Telecommunications employment"),
        ("CES5051100001", "yoy", 1, "Publishing industries employment"),
    ],
    "energy": [
        ("DCOILWTICO", "level", 1, "WTI crude price proxy"),
        ("DHHNGSP", "level", 1, "Henry Hub natural gas price proxy"),
    ],
    "financials": [
        ("T10Y2Y", "level", 1, "10Y-2Y Treasury slope"),
        ("DRTSCILM", "level", -1, "C&I lending standards tightening (inverted)"),
        ("BAMLH0A0HYM2", "level", -1, "High-yield credit spread (inverted)"),
    ],
    "industrials": [
        ("INDPRO", "yoy", 1, "Industrial production"),
        ("AMTMNO", "yoy", 1, "Manufacturers' new orders"),
    ],
    "information_technology": [
        ("IPG3344S", "yoy", 1, "Semiconductor industrial production"),
    ],
    "consumer_staples": [
        ("IPG311S", "yoy", 1, "Food manufacturing production"),
        ("RSXFS", "yoy", 1, "Retail trade sales proxy"),
    ],
    "real_estate": [
        ("HOUST", "yoy", 1, "Housing starts"),
        ("MORTGAGE30US", "level", -1, "30-year mortgage rate (inverted)"),
    ],
    "utilities": [
        ("IPG2211S", "yoy", 1, "Electric power industrial production"),
        ("CES4422000001", "yoy", 1, "Utilities employment"),
    ],
    "health_care": [
        ("IPG3254S", "yoy", 1, "Pharmaceutical production"),
        ("CES6562000101", "yoy", 1, "Health care employment"),
    ],
    "consumer_discretionary": [
        ("PCEC96", "yoy", 1, "Real personal consumption expenditures"),
        ("RSXFS", "yoy", 1, "Retail trade sales"),
    ],
}


def _orientation_score(percentile: float | None, orientation: int) -> float | None:
    if percentile is None:
        return None
    return percentile if orientation > 0 else 1.0 - percentile


def _fred_indicator(
    fred_doc: dict,
    series_id: str,
    mode: str,
    orientation: int,
    label: str,
    as_of: datetime,
) -> dict:
    series = fred_doc.get("series", {}).get(series_id)
    if series is None:
        return {
            "series_id": series_id,
            "label": label,
            "status": "missing",
            "reason": "series not present in recorded FRED snapshot",
        }
    source = fred_doc.get("provider_metadata", {}).get("sources", {}).get(series_id, {})
    summary = summarize_series(
        series,
        as_of=as_of,
        mode=mode,
        source={
            "provider": "FRED",
            "series_id": series_id,
            "source_url": source.get("observations_url"),
            "sha256": source.get("observations_sha256"),
            "retrieved_at": source.get("retrieved_at"),
        },
    )
    if summary.get("status") != "available":
        return {
            "series_id": series_id,
            "label": label,
            "status": summary.get("status", "missing"),
            "reason": summary.get("reason"),
        }
    dates = [date.fromisoformat(d[:10]) for d in series.get("dates", [])]
    values = [float(v) for v in series.get("values", [])]
    pairs = [(d, v) for d, v in zip(dates, values, strict=True) if d <= as_of.date()]
    dates = [pair[0] for pair in pairs]
    values = [pair[1] for pair in pairs]
    if mode == "yoy":
        computed = yoy_series(dates, values)
        metric_dates = [item["date"] for item in computed]
        metric_values = [float(item["value"]) for item in computed]
        step = 3
    else:
        metric_dates = dates
        metric_values = values
        step = 63 if str(series.get("frequency", "")).lower().startswith("daily") else 3
    latest = metric_values[-1]
    if len(metric_values) > step:
        momentum_change = metric_values[-1] - metric_values[-1 - step]
        changes = [metric_values[i] - metric_values[i - step] for i in range(step, len(metric_values))]
    else:
        momentum_change = None
        changes = []
    level_percentile = percentile_rank(metric_values, latest) if len(metric_values) >= 24 else None
    momentum_percentile = percentile_rank(changes, momentum_change) if momentum_change is not None and len(changes) >= 24 else None
    level_score = _orientation_score(level_percentile, orientation)
    momentum_score = _orientation_score(momentum_percentile, orientation)
    if momentum_score is None:
        direction = "insufficient_history"
    elif momentum_score >= 0.6:
        direction = "improving"
    elif momentum_score <= 0.4:
        direction = "deteriorating"
    else:
        direction = "stable"
    meta = SERIES_INDICATOR_META.get(series_id, (label, "United States", "proxy"))
    return {
        "status": "available",
        "series_id": series_id,
        "label": label,
        "economic_relevance": meta[0],
        "geography": meta[1],
        "reliability": meta[2],
        "limitations": "FRED/ALFRED series may be proxies and subject to revision; verify vintage for historical use",
        "mode": mode,
        "orientation": "positive" if orientation > 0 else "negative",
        "latest": latest,
        "date": metric_dates[-1].isoformat(),
        "momentum_change": momentum_change,
        "level_percentile": level_percentile,
        "momentum_percentile": momentum_percentile,
        "level_score": level_score,
        "momentum_score": momentum_score,
        "direction": direction,
        "sample_size": len(metric_values),
        "percentile_sufficient": level_percentile is not None,
        "stale": summary.get("stale", False),
        "freshness": summary.get("freshness"),
        "source": summary.get("source"),
        "unit": summary.get("unit"),
    }


def _filing_indicator(label: str, value: float | None, source_note: str) -> dict:
    if value is None:
        return {"status": "missing", "label": label, "reason": source_note}
    # Filing proxy has no long percentile; map growth sign/magnitude transparently.
    score = max(0.1, min(0.9, 0.5 + value))
    return {
        "status": "available",
        "series_id": label,
        "label": label,
        "economic_relevance": "Company-specific revenue growth proxy for sector operating conditions",
        "geography": "Company reporting geography / global operations",
        "reliability": "single_period_filing_proxy",
        "limitations": "Single-period filing proxy; sign mapping only; not a sector-wide operating index",
        "mode": "filing_growth_proxy",
        "latest": value * 100.0,
        "unit": "% yoy",
        "level_score": score,
        "momentum_score": score,
        "level_percentile": None,
        "momentum_percentile": None,
        "direction": "improving" if value >= 0 else "deteriorating",
        "sample_size": 1,
        "percentile_sufficient": False,
        "percentile_note": "single filing comparison; sign mapping only, no percentile",
        "stale": False,
        "source": {"provider": "issuer filing", "note": source_note},
    }


def _sector_price_view(
    rows: list[dict],
    benchmark_returns: dict,
    fx_dates: list[date],
    fx_values: list[float],
    windows: dict,
) -> dict:
    closes = [float(row["adjusted_close"]) if row.get("adjusted_close") is not None else float(row["close"]) for row in rows]
    dates = [date.fromisoformat(str(row["date"])[:10]) for row in rows]
    returns = {key: trailing_return(closes, sessions) for key, sessions in windows.items()}
    relative = {key: ((1.0 + returns[key]) / (1.0 + benchmark_returns[key]) - 1.0 if returns[key] is not None and benchmark_returns[key] is not None else None) for key in windows}
    eur_returns = eur_adjusted_returns(returns, windows, dates, fx_dates, fx_values)
    volatility = realized_volatility(closes, window=20)
    average_200 = moving_average(closes, 200)
    band = 1.2816 * (volatility or 0.0) / 100.0 * (63.0 / 252.0) ** 0.5 if volatility is not None else None
    return {
        "observation_date": rows[-1]["date"] if rows else None,
        "sessions": len(rows),
        "returns_usd_proxy": returns,
        "returns_eur": eur_returns,
        "relative_returns_vs_spy": relative,
        "drawdown_from_1y_peak": drawdown_from_peak(closes[-252:] if len(closes) > 252 else closes),
        "above_200d_average": bool(closes and average_200 is not None and closes[-1] > average_200),
        "realized_volatility_20d_pct": volatility,
        "return_3m_80pct_band": (
            {
                "low": returns["3m"] - band,
                "high": returns["3m"] + band,
                "basis": "statistical_80pct_band_from_20d_realized_volatility",
            }
            if returns.get("3m") is not None and band is not None
            else None
        ),
        "history_sample": {
            "sessions": len(rows),
            "minimum_for_3y_percentile": 756,
            "percentile_3y_sufficient": len(rows) >= 756,
            "note": "1-year price history only; no 3-year percentile or long regime inference.",
        },
    }


def _market_lead(price_relative_6m: float | None, momentum_score: float | None) -> str:
    if price_relative_6m is None or momentum_score is None:
        return "insufficient_evidence"
    price_strong = price_relative_6m > 0.02
    price_weak = price_relative_6m < -0.02
    activity_improving = momentum_score >= 0.55
    activity_weak = momentum_score <= 0.45
    if price_weak and activity_improving:
        return "weak_price_with_improving_activity"
    if price_weak and activity_weak:
        return "weak_price_with_weakening_activity"
    if price_strong and activity_weak:
        return "strong_price_with_weakening_activity"
    if price_strong and activity_improving:
        return "strong_price_with_improving_activity"
    return "neutral_or_mixed"


def _outlook(
    sector: str,
    classification: str,
    price_view: dict,
    operating: dict,
    lead: str,
) -> dict:
    relative_6m = price_view["relative_returns_vs_spy"].get("6m")
    opportunity = []
    risks = []
    if classification in ("expansion", "recovery"):
        opportunity.append(
            f"{sector} operating indicators are {classification}; average momentum score {operating['momentum_score']:.2f} with {operating['improving_count']} deteriorating signal(s). This is a watchlist signal, not a sector-rotation conclusion without valuation-cycle evidence."  # noqa: E501
        )
    if lead == "weak_price_with_improving_activity":
        opportunity.append("Market price performance is weak while operating activity is improving; research lead for recovery if independent indicators stay positive.")
    if classification == "contraction":
        risks.append(f"{sector} operating indicators are contracting; {operating['deteriorating_count']} indicators deteriorating with level score {operating['level_score']:.2f}.")
    if lead == "strong_price_with_weakening_activity":
        risks.append("Strong price performance is not confirmed by weakening operating activity; valuation/expectations review required.")
    if classification == "insufficient_evidence":
        risks.append("Insufficient operating evidence; price action alone is not treated as recovery.")
    if not opportunity:
        opportunity.append(f"No confirmed operating expansion in {sector}; watch for at least two independent operating indicators to corroborate improvement before classifying recovery.")
    if not risks:
        risks.append("No dominant adverse operating signal in current snapshot; monitor data gaps and proxies.")
    invalidation = [
        "Two or more operating indicators reverse direction for two consecutive prints or quarters",
        "Relative 6m price return crosses the benchmark",
        "Proxy methodology, composition or publication frequency changes",
        "New evidence contradicts the operating signal or shows proxy error",
    ]
    return {
        "opportunities": opportunity,
        "risks": risks,
        "uncertainty": {
            "operating_indicators": operating["indicator_count"],
            "operating_momentum_score": operating["momentum_score"],
            "operating_level_score": operating["level_score"],
            "price_relative_6m": relative_6m,
            "price_history_insufficient_for_3y_percentile": not price_view["history_sample"]["percentile_3y_sufficient"],
            "basis": "operating score vs historical percentiles; price return shown separately",
        },
        "invalidation_conditions": invalidation,
    }


def _build_sector_entry(
    ticker: str,
    sector_name: str,
    sector_id: str,
    rows: list[dict],
    benchmark_returns: dict,
    fx_dates: list[date],
    fx_values: list[float],
    windows: dict,
    fred_doc: dict,
    filing_proxies: dict,
    as_of: datetime,
) -> dict:
    price_view = _sector_price_view(rows, benchmark_returns, fx_dates, fx_values, windows)
    indicators = [_fred_indicator(fred_doc, sid, mode, orientation, label, as_of) for sid, mode, orientation, label in SECTOR_OPERATING_SERIES.get(sector_id, [])]
    indicators.extend(filing_proxies.get(sector_id, []))
    available = [item for item in indicators if item.get("status") == "available"]
    valid_scores = [item for item in available if item.get("level_score") is not None]
    improving_count = sum(1 for item in valid_scores if item.get("direction") == "improving")
    deteriorating_count = sum(1 for item in valid_scores if item.get("direction") == "deteriorating")
    level_score = average([item["level_score"] for item in valid_scores]) if valid_scores else None
    momentum_score = average([item["momentum_score"] for item in valid_scores]) if valid_scores else None
    classification = classify_operating_cycle(
        level_score=level_score,
        momentum_score=momentum_score,
        improving_count=improving_count,
        deteriorating_count=deteriorating_count,
        valid_count=len(valid_scores),
    )
    operating = {
        "classification": classification,
        "indicators": indicators,
        "indicator_count": len(valid_scores),
        "improving_count": improving_count,
        "deteriorating_count": deteriorating_count,
        "level_score": level_score,
        "momentum_score": momentum_score,
        "coverage_note": "two independent operating signals preferred; filing proxies have sign mapping only",
    }
    relative_6m = price_view["relative_returns_vs_spy"].get("6m")
    lead = _market_lead(relative_6m, momentum_score)
    outlook = _outlook(sector_name, classification, price_view, operating, lead)
    return {
        "sector_id": sector_id,
        "sector": sector_name,
        "proxy_etf": ticker,
        "proxy_note": "Sector ETF proxy; fees, currency and concentration differ from index",
        "market_price_view": price_view,
        "operating_cycle_view": operating,
        "classification": classification,
        "market_lead": lead,
        "geographical_scope": {
            "listing_proxy_market": "United States sector ETF listing",
            "underlying_exposure": "Global/company-specific; ETF listing country is not economic exposure",
        },
        "currency_basis": {
            "instrument_currency": "USD",
            "reporting_conversion": "EUR",
            "note": ("returns_eur convert USD proxy returns with EUR/USD; conversion changes currency units, not geographic exposure"),
        },
        "valuation_view": {
            "status": "insufficient_evidence",
            "note": ("Sector valuation percentiles require historical sector P/E or EV/EBITDA; not integrated and not replaced by price return."),
            "missing_evidence": ["sector_fundamental_valuation_history"],
        },
        "rotation_readiness": {
            "sector_rotation_ready": False,
            "present_evidence": (["operating_cycle_evidence"] if len(valid_scores) >= 2 else []) + ["market_price_performance"],
            "missing_evidence": (([] if len(valid_scores) >= 2 else ["operating_cycle_evidence"]) + ["sector_valuation_cycle_evidence"]),
            "conclusion_scope": "watchlist_only_no_sector_rotation_call",
        },
        "opportunities": outlook["opportunities"],
        "risks": outlook["risks"],
        "uncertainty": outlook["uncertainty"],
        "invalidation_conditions": outlook["invalidation_conditions"],
        "returns": price_view["returns_usd_proxy"],
        "relative_returns_vs_spy": price_view["relative_returns_vs_spy"],
        "drawdown_from_1y_peak": price_view["drawdown_from_1y_peak"],
        "above_200d_average": price_view["above_200d_average"],
        "realized_volatility_20d_pct": price_view["realized_volatility_20d_pct"],
        "operating_signal": {
            "value": level_score,
            "direction": ("improving" if improving_count >= 2 else "deteriorating" if deteriorating_count >= 2 else "mixed_or_stable"),
            "source": "FRED/ALFRED and real filing proxies",
            "quality": "composite_operating_score" if valid_scores else "missing",
        },
        "uncertainty_legacy": {
            "return_3m_80pct_band": price_view["return_3m_80pct_band"],
            "operating_proxy_missing": not bool(valid_scores),
        },
    }


def build_sector_conditions(
    sector_fixture: dict,
    fred_doc: dict,
    mops: dict,
    ferrari: dict,
    as_of: datetime,
) -> dict:
    """Build sector panels with separate price, operating, valuation and uncertainty views."""
    prices = sector_fixture.get("prices", {})
    benchmark_rows = rows_available_as_of(prices.get("SPY.US", []), as_of, date_field="date")
    benchmark_closes = [float(row["adjusted_close"]) if row.get("adjusted_close") is not None else float(row["close"]) for row in benchmark_rows]
    windows = {"1m": 21, "3m": 63, "6m": 126, "12m": 250}
    benchmark_returns = {key: trailing_return(benchmark_closes, sessions) for key, sessions in windows.items()}
    fx_series = fred_doc.get("series", {}).get("DEXUSEU", {})
    fx_dates = [date.fromisoformat(d[:10]) for d in fx_series.get("dates", [])]
    fx_values = [float(v) for v in fx_series.get("values", [])]
    # Filing-based operating proxies from real recorded statements.
    tsmc_revenue = _filing_yoy_from_mops(mops)
    ferrari_revenue = _filing_yoy_from_esef(ferrari)
    filing_proxies = {
        "information_technology": [
            _filing_indicator(
                "TSMC Q2 revenue YoY",
                tsmc_revenue,
                "TSMC MOPS 2026Q2 interim vs 2025Q2 comparative",
            )
        ],
        "consumer_discretionary": [
            _filing_indicator(
                "Ferrari FY revenue YoY",
                ferrari_revenue,
                "Ferrari ESEF FY2025 vs FY2024 revenue",
            )
        ],
    }
    sectors = []
    relative_6m_values = []
    breadth_count = 0
    operating_missing = 0
    for symbol, ticker, sector_name, sector_id in SECTOR_PROXIES:
        rows = rows_available_as_of(prices.get(symbol, []), as_of, date_field="date")
        if not rows:
            sectors.append(
                {
                    "sector_id": sector_id,
                    "sector": sector_name,
                    "proxy_etf": ticker,
                    "status": "missing_price",
                }
            )
            operating_missing += 1
            continue
        entry = _build_sector_entry(
            ticker,
            sector_name,
            sector_id,
            rows,
            benchmark_returns,
            fx_dates,
            fx_values,
            windows,
            fred_doc,
            filing_proxies,
            as_of,
        )
        sectors.append(entry)
        relative_6m = entry["relative_returns_vs_spy"].get("6m")
        if relative_6m is not None:
            relative_6m_values.append(relative_6m)
        if entry["above_200d_average"]:
            breadth_count += 1
        if entry["operating_cycle_view"]["indicator_count"] == 0:
            operating_missing += 1
    relative_median = None
    dispersion = None
    if relative_6m_values:
        ordered = sorted(relative_6m_values)
        relative_median = ordered[len(ordered) // 2]
        q1 = ordered[len(ordered) // 4]
        q3 = ordered[(3 * len(ordered)) // 4]
        dispersion = q3 - q1
    return {
        "as_of": iso_utc(as_of),
        "observation_date": benchmark_rows[-1]["date"] if benchmark_rows else None,
        "benchmark": "SPY.US",
        "benchmark_returns": benchmark_returns,
        "benchmark_drawdown_from_1y_peak": drawdown_from_peak(benchmark_closes[-252:] if len(benchmark_closes) > 252 else benchmark_closes),
        "sectors": sectors,
        "market_summary": {
            "sector_count": len(sectors),
            "breadth_above_200d": breadth_count / len(sectors) if sectors else 0.0,
            "median_relative_6m_return": relative_median,
            "relative_6m_dispersion_iqr": dispersion,
            "operating_proxy_missing_count": operating_missing,
            "operating_proxy_missing_share": operating_missing / len(sectors) if sectors else 0.0,
            "operating_indicator_context": ("FRED activity indicators plus real filing proxies; fallback/missing levels noted per sector"),
            "sample_quality": ("11 liquid US sector ETF proxies; price history ~1 year, operating history 2000+ where FRED available"),
        },
        "sector_rotation_conclusion": {
            "status": (
                "supported"
                if sectors and all(item.get("rotation_readiness", {}).get("sector_rotation_ready") for item in sectors if item.get("status") != "missing_price")
                else "not_supported_missing_valuation_cycle_evidence"
            ),
            "ready_sector_count": sum(1 for item in sectors if item.get("rotation_readiness", {}).get("sector_rotation_ready")),
            "sector_count": len(sectors),
            "note": "Operating-cycle and price evidence are separated from fundamental valuation-cycle evidence; sector-rotation conclusions require all three.",
        },
        "sources": {
            "prices": sector_fixture.get("provider_metadata", {}),
            "operating_series": "FRED/ALFRED series mapped per sector; TSMC/Ferrari filing proxies where applicable",
        },
        "usage_limits": [
            "Sector ETFs are proxies, not dated index membership; fees and concentration differ.",
            "Price history has only ~251 sessions; 3-year percentiles are omitted.",
            ("Operating proxies include price, rate and employment series; they are labelled and not equivalent to company revenue."),
            "Sector valuation percentiles are not integrated and are shown as insufficient evidence.",
        ],
    }


def _filing_yoy_from_mops(mops: dict) -> float | None:
    facts = mops.get("facts", [])
    current = next(
        (f for f in facts if f.metric == "revenue" and f.period_start == date(2026, 4, 1) and f.period_end == date(2026, 6, 30)),
        None,
    )
    previous = next(
        (f for f in facts if f.metric == "revenue" and f.period_start == date(2025, 4, 1) and f.period_end == date(2025, 6, 30)),
        None,
    )
    if not current or not previous or not previous.standard_value:
        return None
    return current.standard_value / previous.standard_value - 1.0


def _filing_yoy_from_esef(ferrari: dict) -> float | None:
    facts = ferrari.get("facts", [])
    current = next(
        (f for f in facts if f.metric == "revenue" and f.period_end == date(2025, 12, 31)),
        None,
    )
    previous = next(
        (f for f in facts if f.metric == "revenue" and f.period_end == date(2024, 12, 31)),
        None,
    )
    if not current or not previous or not previous.standard_value:
        return None
    return current.standard_value / previous.standard_value - 1.0
