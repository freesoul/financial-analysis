"""Volatility, VX futures, VIX options and regional market risk panels."""

import math
from datetime import date, datetime

from ..artifacts import iso_utc
from .model import (
    average,
    drawdown_from_peak,
    log_returns,
    percentile_rank,
    realized_volatility,
    standard_deviation,
    trailing_return,
)
from .series import eur_adjusted_returns, rows_available_as_of

MIN_3Y_SESSIONS = 756


def _rolling_realized_vol(values: list[float], window: int = 20) -> list[float]:
    returns = log_returns(values)
    output = []
    for index in range(window - 1, len(returns)):
        output.append(standard_deviation(returns[index - window + 1 : index + 1]) * math.sqrt(252) * 100.0)
    return output


def _drawdown_series(values: list[float]) -> list[float]:
    drawdowns = []
    peak = values[0] if values else 0.0
    for value in values:
        peak = max(peak, value)
        drawdowns.append(value / peak - 1.0 if peak else 0.0)
    return drawdowns


def _vix_futures_panel(vx: dict, as_of: datetime) -> dict:
    contracts = vx.get("contracts", [])
    if len(contracts) < 2:
        return {
            "status": "missing",
            "reason": "front and second standard monthly VX contracts not available",
            "roll_rule": vx.get("provider_metadata", {}).get("roll_rule"),
        }
    panels = []
    for contract in contracts[:2]:
        rows = rows_available_as_of(contract.get("rows", []), as_of, date_field="trade_date")
        latest = rows[-1] if rows else None
        panels.append(
            {
                "expire_date": contract.get("expire_date"),
                "product": contract.get("product_display"),
                "sessions": len(rows),
                "latest": latest,
                "settle": (
                    latest.get("settle")
                    if latest and latest.get("settle") is not None
                    else latest.get("close")
                    if latest
                    else None
                ),
                "source_url": contract.get("source_url"),
                "sha256": contract.get("sha256"),
                "retrieved_at": contract.get("retrieved_at"),
            }
        )
    front = panels[0]
    second = panels[1]
    if front["settle"] is None or second["settle"] is None:
        return {
            "status": "missing",
            "reason": "latest settle missing for front or second VX contract",
            "contracts": panels,
            "roll_rule": vx.get("provider_metadata", {}).get("roll_rule"),
        }
    front_rows = rows_available_as_of(contracts[0].get("rows", []), as_of, date_field="trade_date")
    second_rows = rows_available_as_of(contracts[1].get("rows", []), as_of, date_field="trade_date")
    front_by_date = {row["trade_date"]: row for row in front_rows}
    second_by_date = {row["trade_date"]: row for row in second_rows}
    common_dates = sorted(set(front_by_date) & set(second_by_date))[-60:]
    combined_volumes = [
        int(front_by_date[d]["total_volume"]) + int(second_by_date[d]["total_volume"]) for d in common_dates
    ]
    combined_oi = [
        int(front_by_date[d]["open_interest"]) + int(second_by_date[d]["open_interest"]) for d in common_dates
    ]
    latest_volume = combined_volumes[-1] if combined_volumes else None
    median_volume = sorted(combined_volumes)[len(combined_volumes) // 2] if combined_volumes else None
    median_oi = sorted(combined_oi)[len(combined_oi) // 2] if combined_oi else None
    spread = second["settle"] - front["settle"]
    front_expiry = date.fromisoformat(str(front["expire_date"]))
    if spread > 0:
        structure = "contango"
    elif spread < 0:
        structure = "backwardation"
    else:
        structure = "flat"
    return {
        "status": "available",
        "roll_rule": vx.get("provider_metadata", {}).get("roll_rule"),
        "contracts": panels,
        "term_structure": {
            "front_settle": front["settle"],
            "second_settle": second["settle"],
            "second_minus_front": spread,
            "second_to_front_ratio": second["settle"] / front["settle"] if front["settle"] else None,
            "structure": structure,
        },
        "turnover": {
            "latest_trade_date": common_dates[-1] if common_dates else None,
            "combined_volume": latest_volume,
            "median_60_session_volume": median_volume,
            "volume_vs_60s_median": (
                latest_volume / median_volume if latest_volume is not None and median_volume else None
            ),
            "combined_open_interest": combined_oi[-1] if combined_oi else None,
            "median_60_session_open_interest": median_oi,
            "sessions_in_median": len(common_dates),
            "expiry_within_7_days": (abs((front_expiry - as_of.date()).days) <= 7),
        },
        "sample_quality": {
            "sessions": len(common_dates),
            "long_history_sufficient": False,
            "note": "60-session median used; no long-history percentile is published from 60 sessions.",
        },
        "source_note": "Cboe CFE historical futures data; standard monthly front/second contracts only.",
    }


def _vix_options_panel(options: dict, as_of: datetime) -> dict:
    rows = rows_available_as_of(options.get("rows", []), as_of, date_field="report_date")
    if not rows:
        return {"status": "missing", "reason": "no VIX options report available at cutoff"}
    latest = rows[-1]
    volumes = [int(row["volume"]["total"]) for row in rows if row.get("volume")]
    median_volume = sorted(volumes)[len(volumes) // 2] if volumes else None
    volume = latest.get("volume") or {}
    open_interest = latest.get("open_interest") or {}
    call_volume = volume.get("call")
    put_volume = volume.get("put")
    call_oi = open_interest.get("call")
    put_oi = open_interest.get("put")
    previous_date = rows[-2]["report_date"] if len(rows) > 1 else None
    return {
        "status": "available",
        "report_date": latest["report_date"],
        "effective_open_interest_date": previous_date,
        "effective_open_interest_note": latest.get("effective_open_interest_note"),
        "volume": volume,
        "open_interest": open_interest,
        "put_call_volume_ratio": put_volume / call_volume if call_volume else None,
        "put_call_open_interest_ratio": put_oi / call_oi if call_oi else None,
        "cboe_reported_vix_put_call_ratio": latest.get("vix_put_call_ratio"),
        "turnover": {
            "latest_volume": volume.get("total"),
            "median_60_session_volume": median_volume,
            "volume_vs_60s_median": (
                volume.get("total") / median_volume if volume.get("total") is not None and median_volume else None
            ),
            "sessions_in_median": len(rows),
        },
        "sample_quality": {
            "sessions": len(rows),
            "long_history_sufficient": len(rows) >= MIN_3Y_SESSIONS,
            "note": "Daily VIX options summary has 60 sessions; no long-history percentile published.",
        },
        "expiry_breakdown_available": False,
        "expiry_note": (
            "Public daily summary has aggregate VIX options volume/OI; per-expiry breakdown "
            "and expiry flags are not included."
        ),
    }


def build_volatility_conditions(
    cboe: dict,
    vx: dict,
    options: dict,
    as_of: datetime,
) -> dict:
    """Build VIX/SPX, VX futures and VIX options panels with coverage flags."""
    all_rows = cboe["rows"]
    rows = rows_available_as_of(all_rows, as_of, date_field="date")
    if not rows:
        return {"status": "missing", "reason": "no VIX/SPX session available at cutoff"}
    vix = [float(row["vix_close"]) for row in rows]
    spx = [float(row["spx_close"]) for row in rows]
    latest = rows[-1]
    trailing_3y = vix[-MIN_3Y_SESSIONS:] if len(vix) >= MIN_3Y_SESSIONS else []
    percentile_3y = percentile_rank(trailing_3y, vix[-1]) if len(trailing_3y) >= 252 else None
    daily_changes = [vix[i] - vix[i - 1] for i in range(max(1, len(vix) - 20), len(vix))]
    realised = realized_volatility(spx, window=20)
    rolling_vols = _rolling_realized_vol(spx, window=20)
    realized_percentile = (
        percentile_rank(rolling_vols, realised) if realised is not None and len(rolling_vols) >= 252 else None
    )
    drawdowns = _drawdown_series(spx)
    current_drawdown = drawdowns[-1] if drawdowns else None
    drawdown_percentile = (
        percentile_rank([abs(value) for value in drawdowns], abs(current_drawdown))
        if current_drawdown is not None and len(drawdowns) >= 252
        else None
    )
    if percentile_3y is None:
        stress_band = "insufficient_sample"
    elif percentile_3y >= 0.9:
        stress_band = "high_stress"
    elif percentile_3y >= 0.75:
        stress_band = "elevated"
    elif percentile_3y <= 0.25:
        stress_band = "calm"
    else:
        stress_band = "normal"
    band_width = 1.2816 * (standard_deviation(daily_changes) or 0.0)
    trailing_1y = vix[-252:] if len(vix) >= 252 else vix
    vx_panel = _vix_futures_panel(vx, as_of)
    options_panel = _vix_options_panel(options, as_of)
    missing = [
        "Regional volatility indices (VSTOXX, Nikkei 225 VI, India VIX) not integrated",
        "Credit and market-breadth stress groups are partial in this panel",
    ]
    if options_panel.get("status") != "available":
        missing.append("VIX options daily activity unavailable")
    if vx_panel.get("status") != "available":
        missing.append("VX futures front/second term structure unavailable")
    return {
        "as_of": iso_utc(as_of),
        "observation_date": latest["date"],
        "vix_close": vix[-1],
        "vix_1d_change": vix[-1] - vix[-2] if len(vix) > 1 else 0.0,
        "vix_5d_change": vix[-1] - vix[-6] if len(vix) > 5 else 0.0,
        "vix_percentile_3y": percentile_3y,
        "vix_percentile_3y_sufficient": percentile_3y is not None,
        "vix_percentile_full_history": percentile_rank(vix, vix[-1]) if len(vix) >= 252 else None,
        "vix_20d_variability": standard_deviation(daily_changes),
        "vix_uncertainty_90pct_20d": {
            "low": max(0.0, vix[-1] - band_width),
            "high": vix[-1] + band_width,
            "basis": "statistical_band_from_20d_vix_changes",
        },
        "spx_close": spx[-1],
        "spx_20d_realized_volatility_pct": realised,
        "spx_realized_volatility_percentile": realized_percentile,
        "vix_minus_realized_vol": vix[-1] - realised if realised is not None else None,
        "spx_drawdown_from_peak": current_drawdown,
        "spx_drawdown_percentile": drawdown_percentile,
        "vix_trailing_1y_range": [min(trailing_1y), max(trailing_1y)],
        "stress_band": stress_band,
        "historical_coverage": {
            "vix_spx_sessions": len(rows),
            "start_date": rows[0]["date"],
            "end_date": rows[-1]["date"],
            "minimum_sessions_for_3y_percentile": MIN_3Y_SESSIONS,
            "percentile_3y_sufficient": len(rows) >= MIN_3Y_SESSIONS,
            "minimum_for_drawdown_percentile": 252,
            "drawdown_percentile_sufficient": len(drawdowns) >= 252,
            "note": "Percentiles are omitted when the minimum sample requirement is not met.",
        },
        "vix_futures": vx_panel,
        "vix_options": options_panel,
        "missing_components": missing,
        "portfolio_review_condition": (
            "No single indicator forces a trade; request stress review if multiple groups remain flagged."
        ),
        "sources": {
            "cboe_vix_spx": cboe.get("provider_metadata", {}),
            "vx_futures": vx.get("provider_metadata", {}),
            "vix_options": options.get("provider_metadata", {}),
        },
        "data_quality": {
            "frequency": "daily EOD",
            "note": "VIX has no volume; VX futures and VIX options tracked separately.",
        },
    }


def _market_stats(
    rows: list[dict],
    fx_dates: list[date],
    fx_values: list[float],
    windows: dict[str, int] | None = None,
) -> dict:
    windows = windows or {"1m": 21, "3m": 63, "6m": 126, "12m": 250}
    closes = [
        float(row["adjusted_close"]) if row.get("adjusted_close") is not None else float(row["close"]) for row in rows
    ]
    if not rows:
        return {"status": "missing", "reason": "no price rows at cutoff"}
    observed_dates = [date.fromisoformat(str(row["date"])[:10]) for row in rows]
    returns = {key: trailing_return(closes, sessions) for key, sessions in windows.items()}
    eur_returns = eur_adjusted_returns(returns, windows, observed_dates, fx_dates, fx_values)
    latest_fx = fx_values[-1] if fx_values else None
    return {
        "status": "available",
        "observation_date": rows[-1]["date"],
        "sessions": len(rows),
        "returns_usd_proxy": returns,
        "returns_eur": eur_returns,
        "drawdown_from_peak": drawdown_from_peak(closes),
        "realized_volatility_20d_pct": realized_volatility(closes, window=20),
        "latest_fx_usd_per_eur": latest_fx,
        "history_sufficient_for_3y_percentile": len(rows) >= MIN_3Y_SESSIONS,
        "percentile_note": (
            "Price history is shorter than 3 years; no 3-year percentile is published."
            if len(rows) < MIN_3Y_SESSIONS
            else "Sufficient sample for 3-year percentile."
        ),
    }


def build_regional_market_risk(
    sector_fixture: dict,
    fred_doc: dict,
    as_of: datetime,
) -> dict:
    """Compute independent regional price-risk panels from real ETF proxies."""
    prices = sector_fixture.get("prices", {})
    fx_series = fred_doc.get("series", {}).get("DEXUSEU", {})
    fx_dates = [date.fromisoformat(d[:10]) for d in fx_series.get("dates", [])]
    fx_values = [float(v) for v in fx_series.get("values", [])]
    proxy_map = {
        "us": ["SPY.US"],
        "europe": ["EZU.US"],
        "asia": ["EWJ.US", "MCHI.US", "INDA.US", "EWY.US", "EWT.US"],
    }
    regions = {}
    for region, symbols in proxy_map.items():
        proxies = {}
        valid_returns = []
        valid_realized = []
        drawdowns = []
        for symbol in symbols:
            rows = rows_available_as_of(prices.get(symbol, []), as_of, date_field="date")
            if not rows:
                proxies[symbol] = {"status": "missing"}
                continue
            stats = _market_stats(rows, fx_dates, fx_values)
            proxies[symbol] = stats
            if stats.get("returns_usd_proxy", {}).get("6m") is not None:
                valid_returns.append(stats["returns_usd_proxy"]["6m"])
            if stats.get("realized_volatility_20d_pct") is not None:
                valid_realized.append(stats["realized_volatility_20d_pct"])
            if stats.get("drawdown_from_peak") is not None:
                drawdowns.append(stats["drawdown_from_peak"])
        regions[region] = {
            "region": region,
            "proxies": proxies,
            "proxy_count": len(symbols),
            "valid_proxy_count": len(valid_returns),
            "basket_equal_weight_6m_usd_proxy_return": average(valid_returns) if valid_returns else None,
            "basket_average_20d_realized_vol_pct": average(valid_realized) if valid_realized else None,
            "basket_average_drawdown": average(drawdowns) if drawdowns else None,
            "sample_quality": {
                "proxy_type": "USD-listed equity ETF proxies; local currency and fees differ",
                "history_sessions": max((p.get("sessions", 0) for p in proxies.values()), default=0),
                "3y_percentile_sufficient": all(
                    p.get("history_sufficient_for_3y_percentile", False)
                    for p in proxies.values()
                    if p.get("status") == "available"
                ),
                "missing_share": 1.0 - len(valid_returns) / len(symbols) if symbols else 1.0,
            },
            "sources": sector_fixture.get("provider_metadata", {}),
        }
    return {
        "as_of": iso_utc(as_of),
        "note": "Regional market risk is computed region by region; US volatility is not applied universally.",
        "regions": regions,
    }
