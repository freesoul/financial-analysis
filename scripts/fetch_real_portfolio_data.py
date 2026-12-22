# ruff: noqa: E501
"""Fetch and build a real-market-data diversified reference portfolio demonstration (no paid subscriptions)."""

from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "fixtures" / "real" / "portfolio"
TICKERS = {
    "xom": ("XOM", "USD", "equity", "US integrated energy; XOM research/dependency integration"),
    "dal": ("DAL", "USD", "equity", "US airline; DAL research/dependency integration"),
    "tsm": ("TSM", "USD", "equity", "Taiwan Semiconductor ADR (listed US ADR proxy for Asian semiconductor exposure)"),
    "aapl": ("AAPL", "USD", "equity", "US technology equity"),
    "sap": ("SAP.DE", "EUR", "equity", "European/German software equity"),
    "asml": ("ASML.AS", "EUR", "equity", "European/Netherlands semiconductor equipment equity"),
    "spy": ("SPY", "USD", "fund", "Broad US equity ETF proxy for global equity ETF exposure"),
    "ief": ("IEF", "USD", "government_bond", "US Treasury 7-10y ETF proxy for government bonds"),
    "lqd": ("LQD", "USD", "corporate_bond", "US investment-grade corporate bond ETF"),
    "bil": ("BIL", "USD", "short_duration", "US 1-3m T-bill ETF proxy for short-duration/money-market exposure"),
    "gld": ("GLD", "USD", "listed_precious_metal", "Listed gold trust proxy for gold (not physical vault holding)"),
    "btc": ("BTC-USD", "USD", "crypto", "Bitcoin USD continuous market"),
}
PERIOD1 = int(datetime(2007, 1, 1, tzinfo=UTC).timestamp())
PERIOD2 = int(datetime(2026, 12, 22, tzinfo=UTC).timestamp())


def fetch(symbol: str) -> dict:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?period1={PERIOD1}&period2={PERIOD2}&interval=1d&events=div%2Csplit"
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as response:
                payload = json.load(response)
            result = payload["chart"]["result"][0]
            timestamps = result.get("timestamp") or []
            adj = (((result.get("indicators") or {}).get("adjclose") or [{}])[0]).get("adjclose") or result.get("indicators", {}).get("quote", [{}])[0].get("close", [])
            rows = []
            for ts, close in zip(timestamps, adj, strict=False):
                if close is None or close <= 0:
                    continue
                rows.append({"date": datetime.fromtimestamp(float(ts), tz=UTC).date().isoformat(), "close": round(float(close), 6)})
            return {"status": "ok", "rows": rows, "meta": result.get("meta") or {}, "source_url": url}
        except Exception as exc:
            if attempt == 2:
                return {"status": "error", "error": f"{type(exc).__name__}: {exc}", "rows": [], "source_url": url}
            time.sleep(1.0 + attempt)
    return {"status": "error", "rows": []}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    prices = {}
    metadata = {}
    sources = {}
    raw_series = {}
    for key, (symbol, currency, asset_class, note) in TICKERS.items():
        fetched = fetch(symbol)
        rows = fetched.get("rows") or []
        if not rows:
            raise SystemExit(f"failed to fetch {symbol}: {fetched.get('error')}")
        # Store compact rows with currency and adjusted-total-return flag.
        prices[key] = [{"date": row["date"], "close": row["close"], "currency": currency, "adjusted": True, "source": "Yahoo Finance chart adjusted close"} for row in rows]
        first_date = rows[0]["date"]
        last_date = rows[-1]["date"]
        metadata[key] = {
            "symbol": symbol,
            "currency": currency,
            "asset_class": asset_class,
            "source_proxy_note": note,
            "inception_or_first_observation": first_date,
            "last_observation": last_date,
            "observations": len(rows),
            "price_adjusted_total_return": True,
        }
        sources[symbol] = {"url": fetched["source_url"], "exchange": (fetched.get("meta") or {}).get("exchangeName"), "currency": (fetched.get("meta") or {}).get("currency")}
        raw_series[key] = rows
        print(symbol, len(rows), first_date, last_date, currency)
        time.sleep(0.15)
    # EURUSD=X quotes USD per EUR; convert to EUR per USD for base-EUR FX convention.
    fx_fetch = fetch("EURUSD=X")
    eurusd_rows = fx_fetch.get("rows") or []
    if not eurusd_rows:
        raise SystemExit(f"failed to fetch EURUSD=X: {fx_fetch.get('error')}")
    fx = {"USD": [{"date": row["date"], "rate": round(1.0 / row["close"], 8), "source": "Yahoo Finance EURUSD=X inverted to EUR per USD"} for row in eurusd_rows]}
    # Detailed metadata for risk/stress models.
    metadata["ief"].update({"duration": 7.5, "convexity": 70.0, "credit_spread": 0.0, "issuer_type": "government", "rating": "AA", "liquidity_days": 1, "liquidation_cost_bps": 8})
    metadata["lqd"].update(
        {"duration": 8.5, "convexity": 90.0, "credit_spread": 0.012, "spread_duration": 8.0, "issuer_type": "corporate", "rating": "A", "liquidity_days": 3, "liquidation_cost_bps": 25}
    )
    metadata["bil"].update({"duration": 0.1, "convexity": 0.05, "credit_spread": 0.0, "issuer_type": "government", "liquidity_days": 1, "liquidation_cost_bps": 5})
    metadata["gld"].update({"precious_metal_form": "financial", "metal": "gold", "custodian": "trustee", "liquidity_days": 1, "liquidation_cost_bps": 20})
    metadata["btc"].update({"continuous_trading": True, "custody": "market_exposure_only_no_direct_custody", "liquidity_days": 1, "liquidation_cost_bps": 100})
    metadata["xom"].update({"equity_beta": 0.75, "distribution_yield": 0.035, "equity_scale_m": 430000.0, "shares_m": 4100.0})
    metadata["dal"].update({"equity_beta": 1.2, "distribution_yield": 0.012, "equity_scale_m": 50000.0, "shares_m": 650.0})
    metadata["tsm"].update({"equity_beta": 1.3, "distribution_yield": 0.015, "equity_scale_m": 500000.0, "shares_m": 25900.0})
    metadata["spy"].update({"equity_beta": 1.0, "distribution_yield": 0.013})
    metadata["sap"].update({"equity_beta": 1.0, "distribution_yield": 0.012})
    metadata["asml"].update({"equity_beta": 1.2, "distribution_yield": 0.012})
    metadata["aapl"].update({"equity_beta": 1.15, "distribution_yield": 0.005})
    # Build monthly benchmark series from SPY (total-return adjusted) in USD -> EUR base using FX.
    fx_by_date = {row["date"]: row["rate"] for row in fx["USD"]}
    fx_dates = sorted(fx_by_date)
    import bisect

    def fx_on(d):
        idx = bisect.bisect_right(fx_dates, d) - 1
        return fx_by_date[fx_dates[idx]] if idx >= 0 else None

    month_end = {}
    for row in raw_series["spy"]:
        month_end[(row["date"][:7])] = row
    benchmark_series = []
    for month in sorted(month_end):
        row = month_end[month]
        rate = fx_on(row["date"])
        if rate is not None:
            benchmark_series.append({"date": row["date"], "value": round(row["close"] * rate, 6)})
    # EUR risk-free proxy: synthetic/manual money-market annual rates are not fetched here; use BIL total return converted to EUR as short-rate proxy? Use explicit documented fallback annual rate series based on ECB/EUR short rate proxy approximated from BIL? For integrity use BIL T-bill total return in EUR as risk-free proxy, explicitly named.
    risk_free_series = []
    bil_by_month = {(row["date"][:7]): row for row in raw_series["bil"]}
    for entry in benchmark_series:
        row = bil_by_month.get(entry["date"][:7])
        if row:
            rate = fx_on(row["date"])
            if rate is not None:
                risk_free_series.append({"date": row["date"], "value": row["close"] * rate})
    # Convert risk-free level series to monthly_return frequency? Our helper expects annual rate unless frequency monthly_return; use level not supported. Provide monthly_return series from consecutive levels.
    rf_returns = []
    for i in range(1, len(risk_free_series)):
        prev, curr = risk_free_series[i - 1]["value"], risk_free_series[i]["value"]
        rf_returns.append({"date": risk_free_series[i]["date"], "value": curr / prev - 1.0})
    stress_periods = {
        "gfc_2007_2009": {"start": "2007-10-09", "end": "2009-03-09", "label": "Global financial crisis"},
        "euro_sovereign_2010_2012": {"start": "2010-04-01", "end": "2012-06-30", "label": "European sovereign debt crisis"},
        "covid_2020": {"start": "2020-02-19", "end": "2020-03-23", "label": "COVID crash"},
        "inflation_rates_2022": {"start": "2022-01-03", "end": "2022-10-14", "label": "2022 inflation and interest-rate shock"},
    }
    factor_map = {
        "xom": ["oil_energy", "inflation"],
        "dal": ["oil_energy", "consumer_demand"],
        "tsm": ["semiconductor_demand_capacity", "geopolitical_concentration"],
        "aapl": ["ai_infrastructure_capex", "consumer_demand"],
        "sap": ["ai_infrastructure_capex", "fx"],
        "asml": ["semiconductor_demand_capacity", "ai_infrastructure_capex"],
        "spy": ["consumer_demand"],
        "ief": ["interest_rates", "inflation"],
        "lqd": ["interest_rates", "credit_spreads"],
        "bil": ["interest_rates"],
        "gld": ["inflation"],
        "btc": ["dynamic:crypto"],
    }
    # Daily benchmark and risk-free level series for daily-frequency risk calculations.
    fx_by_day = {row["date"]: row["rate"] for row in fx["USD"]}
    fx_day_dates = sorted(fx_by_day)

    def fx_day(d):
        idx = bisect.bisect_right(fx_day_dates, d) - 1
        return fx_by_day[fx_day_dates[idx]] if idx >= 0 else None

    benchmark_daily = []
    for row in raw_series["spy"]:
        rate = fx_day(row["date"])
        if rate is not None:
            benchmark_daily.append({"date": row["date"], "value": round(row["close"] * rate, 6)})
    bil_daily_levels = []
    for row in raw_series["bil"]:
        rate = fx_day(row["date"])
        if rate is not None:
            bil_daily_levels.append({"date": row["date"], "value": round(row["close"] * rate, 6)})
    payload = {
        "as_of": "2026-12-22",
        "base_currency": "EUR",
        "data_classification": "real_market_data_public_source",
        "source": "Yahoo Finance public chart API (historical adjusted close, daily observations); EURUSD=X inverted to EUR per USD",
        "retrieval_timestamp_utc": datetime.now(UTC).isoformat(),
        "source_notes": [
            "Real observed historical market data from a permitted public source, not generated synthetic history.",
            "Adjusted close prices are total-return-aware where the provider supplies adjusted closes; distributions are therefore embedded in price returns and cash dividends are not added again for these assets.",
            "Proxies: TSM US ADR for Asian semiconductor exposure; SPY broad US equity ETF; IEF/LQD/BIL US bond/short-duration ETFs; GLD listed financial gold (not physical vaulted gold); BTC-USD continuous crypto market. No real physical gold or European government bond fund was fetched.",
            "Region coverage: US equities/ETFs, European EUR equities (SAP.DE, ASML.AS), Asian semiconductor via TSM ADR; no direct Japanese/China-listed equity. EUR and USD cash only.",
            "Daily observations begin 2007-01-01 (provider/intended window); asset inception dates identified per metadata. Dot-com collapse is not covered by this real dataset and is not presented as observed here.",
        ],
        "benchmark": {
            "id": "real_spy_eur_total_return",
            "name": "SPY adjusted close converted to EUR (broad equity benchmark proxy)",
            "currency": "EUR",
            "frequency": "monthly_return",
            "series": benchmark_series,
            "daily_series": benchmark_daily,
        },
        "risk_free": {
            "id": "real_bil_eur_total_return",
            "name": "BIL T-bill ETF adjusted close converted to EUR (short-rate proxy, monthly return)",
            "currency": "EUR",
            "frequency": "monthly_return",
            "series": rf_returns,
            "daily_series": bil_daily_levels,
            "daily_series_kind": "level",
        },
        "prices": prices,
        "fx": fx,
        "stress_periods": stress_periods,
        "instrument_metadata": metadata,
        "economic_factor_map": factor_map,
        "provider_sources": sources,
        "inception_dates": {key: metadata[key]["inception_or_first_observation"] for key in metadata},
        "_raw_spy_monthly_for_portfolio": benchmark_series,
    }
    (OUT / "real_market_data.json").write_text(json.dumps(payload, separators=(",", ":")) + "\n", encoding="utf-8")
    print("wrote", OUT / "real_market_data.json", "benchmark obs", len(benchmark_series))


if __name__ == "__main__":
    main()
