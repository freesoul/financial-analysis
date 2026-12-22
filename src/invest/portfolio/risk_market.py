# pylint: disable=line-too-long,too-many-lines,unused-argument,unused-variable,chained-comparison,unnecessary-comprehension,missing-function-docstring,too-many-locals,too-many-branches,too-many-statements,too-many-arguments,too-many-positional-arguments,too-many-nested-blocks,too-many-return-statements,consider-using-enumerate,consider-using-generator,disallowed-name
# ruff: noqa: E501
"""Historical market-data alignment, performance, risk metrics, correlations and asset-class risk models."""

from __future__ import annotations

import copy
import json
import math
from datetime import date, datetime
from pathlib import Path

from ..errors import EvidenceError, ValidationError
from .accounting import compute_portfolio, merge_fx_rates

DEFAULT_RISK_CONFIG = {
    "observation_window": 60,
    "min_observations": 24,
    "confidence_level": 0.95,
    "rolling_window": 12,
    "periods_per_year": 12,
    "max_stale_days": 45,
    "risk_free_annual": 0.02,
    "benchmark_id": "global_equity_eur",
    "downside_threshold": 0.0,
    "covariance_min_observations": 24,
    "liquidity_horizons_days": [1, 5, 30],
    "max_tolerable_drawdown": 0.35,
    "liquidity_requirement_base": 5000.0,
    "planned_withdrawal_base": 3000.0,
    "liquidation_costs_bps": {
        "equity": 10,
        "equity_etf": 8,
        "fund": 15,
        "government_bond": 8,
        "corporate_bond": 25,
        "short_duration": 5,
        "money_market": 2,
        "overnight_rate_etf": 5,
        "cash": 0,
        "physical_precious_metal": 200,
        "listed_precious_metal": 20,
        "crypto": 100,
        "reit": 25,
        "default": 40,
    },
    "liquidation_days": {
        "equity": 1,
        "equity_etf": 1,
        "fund": 5,
        "government_bond": 1,
        "corporate_bond": 5,
        "short_duration": 1,
        "money_market": 1,
        "overnight_rate_etf": 1,
        "cash": 0,
        "physical_precious_metal": 30,
        "listed_precious_metal": 5,
        "crypto": 1,
        "reit": 5,
        "default": 30,
    },
}

ASSET_CLASS_ALIASES = {
    "stock": "equity",
    "etf": "equity_etf",
    "fund": "fund",
    "bond": "corporate_bond",
    "government_bond": "government_bond",
    "treasury": "government_bond",
    "money_market": "money_market",
    "money_market_fund": "money_market",
    "cash": "cash",
    "precious_metal": "physical_precious_metal",
    "gold_etf": "listed_precious_metal",
    "gold": "physical_precious_metal",
    "crypto": "crypto",
    "reit": "reit",
}


def _parse_date(value) -> date | None:
    if value is None:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    text = str(value)[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def normalize_asset_class(value: str | None, instrument_metadata: dict | None = None) -> str:
    meta = instrument_metadata or {}
    explicit = str(meta.get("risk_asset_class") or value or "default").strip().lower().replace(" ", "_")
    if explicit in {
        "government_bond",
        "corporate_bond",
        "short_duration",
        "money_market",
        "overnight_rate_etf",
        "cash",
        "physical_precious_metal",
        "listed_precious_metal",
        "crypto",
        "reit",
        "equity",
        "equity_etf",
        "fund",
    }:
        return explicit
    if explicit in ASSET_CLASS_ALIASES:
        return ASSET_CLASS_ALIASES[explicit]
    if "money_market" in explicit:
        return "money_market"
    if "overnight" in explicit:
        return "overnight_rate_etf"
    if "bond" in explicit or "fixed" in explicit:
        if meta.get("issuer_type") in {"government", "sovereign", "treasury"} or meta.get("credit_spread") == 0:
            return "government_bond"
        if meta.get("duration") is not None and float(meta.get("duration") or 0) <= 1.0:
            return "short_duration"
        return "corporate_bond"
    if "gold" in explicit or "precious" in explicit or "silver" in explicit:
        if meta.get("precious_metal_form") == "physical" or meta.get("nontradable") or meta.get("external_asset"):
            return "physical_precious_metal"
        return "listed_precious_metal"
    if "crypto" in explicit or "digital" in explicit:
        return "crypto"
    if "reit" in explicit:
        return "reit"
    if "etf" in explicit:
        return "equity_etf"
    if "fund" in explicit:
        return "fund"
    if "equity" in explicit:
        return "equity"
    return "default"


def load_market_data(path_or_payload) -> dict:
    if isinstance(path_or_payload, (str, Path)):
        path = Path(path_or_payload)
        if not path.exists():
            raise EvidenceError(f"market data file not found: {path}")
        payload = json.loads(path.read_text(encoding="utf-8"))
    elif isinstance(path_or_payload, dict):
        payload = path_or_payload
    else:
        raise ValidationError("market_data must be a path or JSON object")
    return normalize_market_data(payload)


def normalize_market_data(payload: dict) -> dict:
    data = copy.deepcopy(payload or {})
    prices = {}
    raw_prices = data.get("prices") or {}
    if isinstance(raw_prices, list):
        for row in raw_prices:
            key = str(row.get("listing_id") or row.get("symbol") or row.get("ticker") or "").upper()
            if not key:
                continue
            prices.setdefault(key, []).append(row)
        raw_prices = prices
    normalized_prices = {}
    for key, rows in raw_prices.items():
        clean = []
        for row in rows or []:
            row_date = _parse_date(row.get("date") or row.get("as_of"))
            close = row.get("close")
            if close is None:
                close = row.get("price")
            if close is None:
                close = row.get("adjusted_close")
            if row_date is None or close is None:
                continue
            clean.append(
                {
                    "date": row_date.isoformat(),
                    "close": float(close),
                    "currency": str(row.get("currency") or "").upper() or None,
                    "source": row.get("source") or "market_data",
                    "adjusted": bool(row.get("adjusted", row.get("adjusted_close") is not None)),
                }
            )
        clean.sort(key=lambda item: item["date"])
        normalized_prices[str(key)] = clean
        if str(key).upper() not in normalized_prices:
            normalized_prices[str(key).upper()] = clean
    data["prices"] = normalized_prices

    def _series_normalize(raw):
        rows = raw.get("series") if isinstance(raw, dict) else raw
        clean = []
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            row_date = _parse_date(row.get("date") or row.get("as_of"))
            value = row.get("close")
            if value is None:
                value = row.get("value")
            if value is None:
                value = row.get("level")
            if row_date is None or value is None:
                continue
            clean.append({"date": row_date.isoformat(), "value": float(value)})
        clean.sort(key=lambda item: item["date"])
        result = dict(raw) if isinstance(raw, dict) else {}
        result["series"] = clean
        return result

    data["benchmark"] = _series_normalize(data.get("benchmark") or {}) if data.get("benchmark") else {}
    data["risk_free"] = _series_normalize(data.get("risk_free") or {}) if data.get("risk_free") else {}
    fx = {}
    for currency, entries in (data.get("fx") or {}).items():
        clean = []
        if isinstance(entries, list):
            for row in entries:
                if not isinstance(row, dict):
                    continue
                row_date = _parse_date(row.get("date") or row.get("as_of"))
                rate = row.get("rate")
                if row_date is not None and rate is not None:
                    clean.append({"date": row_date.isoformat(), "rate": float(rate), "source": row.get("source") or "market_data_fx"})
        clean.sort(key=lambda item: item["date"])
        fx[str(currency).upper()] = clean
    data["fx"] = fx
    data.setdefault("stress_periods", {})
    data.setdefault("instrument_metadata", {})
    data.setdefault("economic_factor_map", {})
    return data


def inject_market_fx(portfolio: dict, market_data: dict) -> dict:
    updated = copy.deepcopy(portfolio)
    fx = market_data.get("fx") or {}
    if fx:
        merge_fx_rates(updated, {"fx_rates": {currency: {"history": [{"as_of": row["date"], "rate": row["rate"], "source": row.get("source")} for row in rows]} for currency, rows in fx.items()}})
    return updated


def _fx_series_lookup(market_data: dict, currency: str, base_currency: str, cutoff: date | None = None) -> list[tuple[date, float]]:
    currency = str(currency or base_currency).upper()
    base_currency = str(base_currency or "EUR").upper()
    if currency == base_currency:
        return []
    rows = (market_data.get("fx") or {}).get(currency) or []
    result = []
    for row in rows:
        row_date = _parse_date(row.get("date"))
        if row_date is None:
            continue
        if cutoff is not None and row_date > cutoff:
            continue
        result.append((row_date, float(row["rate"])))
    result.sort(key=lambda item: item[0])
    return result


def _fx_rate_on_or_before(market_data: dict, currency: str, base_currency: str, on_date: date) -> tuple[float | None, date | None]:
    if str(currency or base_currency).upper() == str(base_currency or "EUR").upper():
        return 1.0, on_date
    rows = _fx_series_lookup(market_data, currency, base_currency, cutoff=on_date)
    if not rows:
        return None, None
    return rows[-1][1], rows[-1][0]


def _price_series_for_asset(market_data: dict, position: dict, instrument_metadata: dict | None = None) -> list[dict]:
    prices = market_data.get("prices") or {}
    keys = [
        position.get("listing_id"),
        position.get("listing_id") and str(position["listing_id"]).upper(),
        position.get("symbol"),
        str(position.get("symbol") or "").upper(),
        position.get("instrument_id"),
        str(position.get("instrument_id") or "").upper(),
    ]
    for key in keys:
        if key and key in prices and prices[key]:
            return prices[key]
    return []


def _series_value_on_or_before(rows: list[dict], on_date: date, *, max_stale_days: int = 45) -> tuple[float | None, str | None, int | None]:
    best = None
    for row in rows:
        row_date = _parse_date(row.get("date"))
        if row_date is None or row_date > on_date:
            continue
        best = row
    if not best:
        return None, None, None
    row_date = _parse_date(best.get("date"))
    age = (on_date - row_date).days if row_date else None
    if age is not None and age > max_stale_days:
        return None, best.get("date"), age
    return float(best["close"]), best.get("date"), age


def _benchmark_dates(market_data: dict, start: date, end: date, frequency: str = "monthly") -> list[date]:
    benchmark_rows = (market_data.get("benchmark") or {}).get("series") or []
    dates = []
    for row in benchmark_rows:
        row_date = _parse_date(row.get("date"))
        if row_date and start <= row_date <= end:
            if frequency == "monthly":
                if row_date.day >= 24 or row is benchmark_rows[-1]:
                    dates.append(row_date)
            else:
                dates.append(row_date)
    if not dates:
        dates = [d for d in _all_price_dates(market_data) if start <= d <= end]
    deduped = []
    seen_months = set()
    for row_date in sorted(dates):
        key = (row_date.year, row_date.month) if frequency == "monthly" else row_date
        if key in seen_months:
            continue
        seen_months.add(key)
        deduped.append(row_date)
    return deduped


def _all_price_dates(market_data: dict) -> list[date]:
    found = set()
    for rows in (market_data.get("prices") or {}).values():
        for row in rows or []:
            row_date = _parse_date(row.get("date"))
            if row_date:
                found.add(row_date)
    for rows in (market_data.get("benchmark") or {}).get("series") or []:
        row_date = _parse_date(rows.get("date"))
        if row_date:
            found.add(row_date)
    return sorted(found)


def _returns_from_prices(prices: list[float | None]) -> list[float | None]:
    out = []
    for idx in range(1, len(prices)):
        prev, curr = prices[idx - 1], prices[idx]
        if prev in (None, 0) or curr is None:
            out.append(None)
        else:
            out.append(curr / prev - 1.0)
    return out


def _asset_return_panel(computed: dict, market_data: dict, as_of: date, config: dict) -> dict:
    base_currency = str(computed.get("base_currency") or "EUR").upper()
    max_stale = int(config.get("max_stale_days") or 45)
    positions = [row for row in computed.get("positions") or [] if float(row.get("market_value_base") or 0.0) > 0]
    total_nav = float((computed.get("totals") or {}).get("total_net_assets") or 0.0)
    # Aggregate lots by listing/instrument while retaining identity.
    holdings = {}
    for row in positions:
        key = row.get("listing_id") or row.get("instrument_id") or row.get("symbol")
        if key not in holdings:
            holdings[key] = {**row, "market_value_base": 0.0, "market_value_local": 0.0, "quantity": 0.0}
        holdings[key]["market_value_base"] += float(row.get("market_value_base") or 0.0)
        holdings[key]["market_value_local"] += float(row.get("market_value_local") or 0.0)
        holdings[key]["quantity"] += float(row.get("quantity") or 0.0)
    assets = []
    meta_map = market_data.get("instrument_metadata") or {}
    for key, row in sorted(holdings.items()):
        meta = meta_map.get(row.get("listing_id")) or meta_map.get(row.get("instrument_id")) or meta_map.get(row.get("symbol")) or {}
        meta = meta or {}
        asset_class = normalize_asset_class(row.get("asset_class"), meta)
        series = _price_series_for_asset(market_data, row, meta)
        assets.append(
            {
                "asset_id": str(key),
                "listing_id": row.get("listing_id"),
                "instrument_id": row.get("instrument_id"),
                "issuer_id": row.get("issuer_id"),
                "symbol": row.get("symbol"),
                "name": row.get("name"),
                "currency": str(row.get("currency") or base_currency).upper(),
                "asset_class": asset_class,
                "market_value_base": float(row.get("market_value_base") or 0.0),
                "weight": (float(row.get("market_value_base") or 0.0) / total_nav) if total_nav else 0.0,
                "quantity": float(row.get("quantity") or 0.0),
                "metadata": meta,
                "locked": bool(row.get("locked") or row.get("restricted") or row.get("nontradable")),
                "price_rows": series,
                "price_coverage": "missing_price_history" if not series else "available",
            }
        )
    cash_total = float((computed.get("totals") or {}).get("total_cash") or 0.0)
    if cash_total > 0:
        assets.append(
            {
                "asset_id": "CASH",
                "listing_id": None,
                "instrument_id": None,
                "issuer_id": "cash",
                "symbol": "CASH",
                "name": "Cash and deposits",
                "currency": base_currency,
                "asset_class": "cash",
                "market_value_base": cash_total,
                "weight": (cash_total / total_nav) if total_nav else 0.0,
                "quantity": cash_total,
                "metadata": {"nominal_preservation": True, "counterparty": "custodian/broker-deposit"},
                "locked": False,
                "price_rows": [],
                "price_coverage": "constant_principal",
            }
        )
    date_candidates = _benchmark_dates(market_data, date(1990, 1, 1), as_of)
    if len(date_candidates) < 2:
        all_dates = _all_price_dates(market_data)
        date_candidates = [d for d in all_dates if d <= as_of]
    if len(date_candidates) < 2:
        return {
            "dates": [],
            "assets": assets,
            "returns": {},
            "base_currency": base_currency,
            "coverage": {"status": "insufficient_history", "observations": 0},
            "weights": {asset["asset_id"]: asset["weight"] for asset in assets},
        }

    prices_by_asset = {}
    coverage = {}
    for asset in assets:
        series = asset["price_rows"]
        if not series:
            # Cash/cash-like assets preserve nominal local value; other missing series are flagged and held constant only for coverage diagnostics.
            prices_by_asset[asset["asset_id"]] = [1.0] * len(date_candidates) if asset["asset_class"] in {"cash", "money_market", "short_duration"} else [None] * len(date_candidates)
            coverage[asset["asset_id"]] = {
                "status": "constant_nominal" if asset["asset_class"] in {"cash", "money_market", "short_duration"} else "missing_price_history",
                "observations": 0,
                "stale_periods": 0,
            }
            continue
        local_series = []
        stale_count = 0
        missing_count = 0
        for on_date in date_candidates:
            price, _price_date, age = _series_value_on_or_before(series, on_date, max_stale_days=max_stale)
            if price is None:
                local_series.append(None)
                missing_count += 1
            else:
                if age is not None and age > 15:
                    stale_count += 1
                local_series.append(price)
        if asset["currency"] != base_currency:
            base_series = []
            for on_date, local_price in zip(date_candidates, local_series, strict=True):
                fx_rate, fx_date = _fx_rate_on_or_before(market_data, asset["currency"], base_currency, on_date)
                if local_price is None or fx_rate is None:
                    base_series.append(None)
                else:
                    if fx_date and (on_date - fx_date).days > max_stale:
                        stale_count += 1
                    base_series.append(local_price * fx_rate)
            prices_by_asset[asset["asset_id"]] = base_series
        else:
            prices_by_asset[asset["asset_id"]] = local_series
        valid = [p for p in prices_by_asset[asset["asset_id"]] if p is not None]
        coverage[asset["asset_id"]] = {
            "status": "available" if len(valid) >= 2 else "insufficient_observations",
            "observations": len(valid),
            "stale_periods": stale_count,
            "missing_periods": missing_count,
            "currency_converted": asset["currency"] != base_currency,
            "price_start": valid and series[0].get("date"),
            "price_end": valid and series[-1].get("date"),
        }
    available_assets = [asset for asset in assets if any(p is not None for p in prices_by_asset.get(asset["asset_id"], [])) and coverage[asset["asset_id"]]["status"] != "missing_price_history"]
    filtered_dates = []
    for idx in range(1, len(date_candidates)):
        usable = [asset for asset in available_assets if prices_by_asset[asset["asset_id"]][idx] is not None and prices_by_asset[asset["asset_id"]][idx - 1] is not None]
        if usable:
            filtered_dates.append(idx)
    # Keep a common monthly calendar; retain missing as None and report.
    returns = {}
    for asset in assets:
        asset_returns = [None] * (len(date_candidates) - 1)
        series = prices_by_asset.get(asset["asset_id"], [])
        if coverage[asset["asset_id"]]["status"] in {"constant_nominal", "missing_price_history"}:
            asset_returns = [0.0] * (len(date_candidates) - 1) if coverage[asset["asset_id"]]["status"] == "constant_nominal" else asset_returns
        else:
            raw_returns = _returns_from_prices(series)
            asset_returns = raw_returns
        returns[asset["asset_id"]] = asset_returns
    return {
        "dates": [d.isoformat() for d in date_candidates],
        "assets": assets,
        "returns": returns,
        "base_currency": base_currency,
        "coverage": {
            "status": "available" if any(any(v is not None for v in rets) for rets in returns.values()) else "insufficient_history",
            "observations": max(0, len(date_candidates) - 1),
            "assets": coverage,
            "stale_price_handling": f"monthly forward-fill limited to {max_stale} days; older observations treated as missing",
            "calendar": "month-end benchmark dates; varying trading calendars aligned by date/forward-fill with missing flags",
        },
        "weights": {asset["asset_id"]: asset["weight"] for asset in assets},
    }


def _weighted_return(returns_by_asset: dict, weights: dict, index: int) -> tuple[float | None, float, list[str]]:
    total_weight = 0.0
    weighted = 0.0
    missing_assets = []
    for asset_id, weight in weights.items():
        if weight <= 0:
            continue
        series = returns_by_asset.get(asset_id) or []
        if index >= len(series) or series[index] is None:
            missing_assets.append(asset_id)
            continue
        weighted += weight * float(series[index])
        total_weight += weight
    if total_weight <= 0:
        return None, 0.0, missing_assets
    return weighted / total_weight, total_weight, missing_assets


def _benchmark_returns(market_data: dict, dates: list[str], base_currency: str) -> list[float | None]:
    rows = (market_data.get("benchmark") or {}).get("series") or []
    by_date = {row["date"]: float(row["value"]) for row in rows if row.get("date")}
    aligned = []
    for date_text in dates:
        if date_text in by_date:
            aligned.append(by_date[date_text])
        else:
            prior = [row for row in rows if row.get("date") and row["date"] <= date_text]
            aligned.append(float(prior[-1]["value"]) if prior else None)
    return _returns_from_prices(aligned)


def _risk_free_monthly(market_data: dict, dates: list[str], config: dict, base_currency: str) -> list[float]:
    rows = (market_data.get("risk_free") or {}).get("series") or []
    if rows:
        by_date = {row["date"]: float(row["value"]) for row in rows if row.get("date")}
        aligned = []
        for date_text in dates:
            if date_text in by_date:
                aligned.append(by_date[date_text])
            else:
                prior = [row for row in rows if row.get("date") and row["date"] <= date_text]
                aligned.append(float(prior[-1]["value"]) if prior else None)
        if any(v is not None for v in aligned):
            # Risk-free series may be annual yield/rate or monthly return; interpret as annual rate unless explicitly marked monthly_return.
            labeled_monthly = str((market_data.get("risk_free") or {}).get("frequency") or "").lower() == "monthly_return"
            if labeled_monthly:
                return [float(v) for v in aligned[1:] if v is not None]
            rates = [float(v) for v in aligned if v is not None]
            return [(1.0 + max(-0.5, min(0.5, rate))) ** (1.0 / 12.0) - 1.0 for rate in rates[1:]]
    annual = float(config.get("risk_free_annual") if config.get("risk_free_annual") is not None else 0.02)
    monthly = (1.0 + annual) ** (1.0 / 12.0) - 1.0
    return [monthly] * max(0, len(dates) - 1)


def calculate_risk_metrics(
    returns: list[float],
    *,
    benchmark_returns: list[float] | None = None,
    risk_free_returns: list[float] | None = None,
    confidence_level: float = 0.95,
    periods_per_year: int = 12,
    min_observations: int = 24,
    rolling_window: int = 12,
    downside_threshold: float = 0.0,
) -> dict:
    """Calculate portfolio risk metrics from periodic arithmetic returns with sample/uncertainty diagnostics."""
    clean = [float(r) for r in returns if r is not None and math.isfinite(float(r))]
    n = len(clean)
    benchmarks = [float(r) for r in (benchmark_returns or []) if r is not None and math.isfinite(float(r))]
    rf = [float(r) for r in (risk_free_returns or []) if r is not None and math.isfinite(float(r))]
    if n < 2:
        return {"status": "insufficient_observations", "n_obs": n, "minimum_required": min_observations, "metrics": {}, "uncertainty": {"reason": "fewer than two observations"}}
    mean_r = sum(clean) / n
    var_r = sum((r - mean_r) ** 2 for r in clean) / (n - 1) if n > 1 else 0.0
    std_r = math.sqrt(var_r)
    ann_vol = std_r * math.sqrt(periods_per_year)
    downside = [min(0.0, r - downside_threshold) for r in clean]
    downside_var = sum(v * v for v in downside) / n
    downside_vol = math.sqrt(downside_var) * math.sqrt(periods_per_year)
    wealth = [1.0]
    for r in clean:
        wealth.append(wealth[-1] * (1.0 + r))
    peak = wealth[0]
    max_dd = 0.0
    peak_idx = 0
    trough_idx = 0
    dd_series = [0.0]
    for idx, value in enumerate(wealth):
        if value > peak:
            peak = value
            peak_idx = idx
        dd = value / peak - 1.0 if peak else 0.0
        dd_series.append(dd)
        if dd < max_dd:
            max_dd = dd
            trough_idx = idx
    recovery_idx = None
    if max_dd < 0 and trough_idx < len(wealth):
        for idx in range(trough_idx, len(wealth)):
            if wealth[idx] >= wealth[peak_idx] and idx > peak_idx:
                recovery_idx = idx
                break
    duration_periods = (recovery_idx - peak_idx) if recovery_idx is not None else (len(wealth) - 1 - peak_idx if peak_idx is not None else None)
    total_return = wealth[-1] - 1.0
    annualized_return = (1.0 + total_return) ** (periods_per_year / n) - 1.0 if total_return > -1 else -1.0
    sorted_returns = sorted(clean)
    tail_prob = max(0.0, min(1.0, 1.0 - float(confidence_level)))
    percentile_idx = min(len(sorted_returns) - 1, max(0, math.floor(tail_prob * (len(sorted_returns) - 1))))
    quantile = sorted_returns[percentile_idx]
    var_hist = max(0.0, -quantile)
    tail = [r for r in sorted_returns if r <= quantile]
    cvar_hist = max(0.0, -sum(tail) / len(tail)) if tail else var_hist
    rf_aligned = rf[:n] if len(rf) >= n else rf + [float((1.0 + 0.02) ** (1.0 / periods_per_year) - 1.0)] * max(0, n - len(rf))
    excess = [clean[i] - (rf_aligned[i] if i < len(rf_aligned) else 0.0) for i in range(n)]
    mean_excess = sum(excess) / n
    annual_excess = mean_excess * periods_per_year
    sharpe = annual_excess / ann_vol if ann_vol > 0 else None
    sortino = annual_excess / downside_vol if downside_vol > 0 else None
    calmar = annualized_return / abs(max_dd) if max_dd < 0 else None
    beta = None
    tracking_error = None
    information_ratio = None
    correlation = None
    active = []
    if len(benchmarks) >= n:
        bench = benchmarks[-n:]
        mean_b = sum(bench) / n
        var_b = sum((b - mean_b) ** 2 for b in bench) / (n - 1) if n > 1 else 0.0
        cov = sum((clean[i] - mean_r) * (bench[i] - mean_b) for i in range(n)) / (n - 1) if n > 1 else 0.0
        if var_b > 0:
            beta = cov / var_b
            correlation = cov / (std_r * math.sqrt(var_b)) if std_r > 0 else None
        active = [clean[i] - bench[i] for i in range(n)]
        active_mean = sum(active) / n
        active_var = sum((a - active_mean) ** 2 for a in active) / (n - 1) if n > 1 else 0.0
        tracking_error = math.sqrt(active_var) * math.sqrt(periods_per_year)
        information_ratio = (active_mean * periods_per_year / tracking_error) if tracking_error > 0 else None
    rolling = []
    window = max(2, int(rolling_window or 12))
    if n >= window:
        for end_idx in range(window, n + 1):
            window_returns = clean[end_idx - window : end_idx]
            w_mean = sum(window_returns) / window
            w_var = sum((r - w_mean) ** 2 for r in window_returns) / max(1, window - 1)
            w_vol = math.sqrt(w_var) * math.sqrt(periods_per_year)
            w_down = [min(0.0, r) for r in window_returns]
            w_down_vol = math.sqrt(sum(v * v for v in w_down) / window) * math.sqrt(periods_per_year)
            rolling.append(
                {
                    "end_index": end_idx,
                    "annualized_volatility": w_vol,
                    "annualized_return": (math.prod(1.0 + r for r in window_returns) ** (periods_per_year / window) - 1.0),
                    "sharpe": ((w_mean - (sum(rf_aligned[end_idx - window : end_idx]) / window)) * periods_per_year / w_vol) if w_vol > 0 else None,
                    "downside_volatility": w_down_vol,
                }
            )
    enough = n >= int(min_observations)
    vol_se = ann_vol / math.sqrt(2.0 * n) if n > 0 else None
    return {
        "status": "ok" if enough else "insufficient_observations",
        "n_obs": n,
        "minimum_required": int(min_observations),
        "periods_per_year": periods_per_year,
        "period_start_index": 0,
        "period_end_index": n,
        "total_return": total_return,
        "annualized_return": annualized_return,
        "annualized_volatility": ann_vol,
        "downside_volatility": downside_vol,
        "max_drawdown": max_dd,
        "drawdown_duration_periods": duration_periods,
        "drawdown_recovery_periods": recovery_idx,
        "recovered": recovery_idx is not None,
        "drawdown_series": dd_series[1:],
        "historical_var": var_hist,
        "confidence_level": float(confidence_level),
        "historical_cvar_expected_shortfall": cvar_hist,
        "historical_cvar": cvar_hist,
        "beta": beta,
        "correlation_to_benchmark": correlation,
        "sharpe_ratio": sharpe,
        "sortino_ratio": sortino,
        "calmar_ratio": calmar,
        "tracking_error": tracking_error,
        "information_ratio": information_ratio,
        "rolling": {"window": window, "metrics": rolling},
        "uncertainty": {
            "sample_size": n,
            "sufficient_for_configured_minimum": enough,
            "volatility_standard_error_approx": vol_se,
            "confidence_level": float(confidence_level),
            "var_quantile_observation_count": len(tail),
            "note": "Historical VaR/CVaR are sample quantiles; small samples and missing/stale observations widen uncertainty and are not estimates of maximum loss."
            if enough
            else "Sample is below configured minimum; metrics are reported for diagnostics only and covariance/stress estimates must not be treated as authoritative.",
        },
        "metrics": {
            "annualized_volatility": ann_vol,
            "downside_volatility": downside_vol,
            "max_drawdown": max_dd,
            "historical_var": var_hist,
            "historical_cvar": cvar_hist,
            "beta": beta,
            "sharpe_ratio": sharpe,
            "sortino_ratio": sortino,
            "calmar_ratio": calmar,
            "tracking_error": tracking_error,
            "information_ratio": information_ratio,
        },
    }


def _correlation_matrix(asset_ids: list[str], aligned_returns: list[list[float]]) -> list[list[float | None]]:
    n_assets = len(asset_ids)
    matrix = [[None] * n_assets for _ in range(n_assets)]
    for i in range(n_assets):
        matrix[i][i] = 1.0
        for j in range(i + 1, n_assets):
            xs, ys = aligned_returns[i], aligned_returns[j]
            if len(xs) < 2:
                continue
            mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
            cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
            vx = sum((x - mx) ** 2 for x in xs)
            vy = sum((y - my) ** 2 for y in ys)
            value = cov / math.sqrt(vx * vy) if vx > 0 and vy > 0 else None
            matrix[i][j] = matrix[j][i] = value
    return matrix


def correlation_and_diversification_analysis(
    returns_by_asset: dict[str, list[float | None]],
    weights: dict[str, float],
    *,
    dates: list[str] | None = None,
    benchmark_returns: list[float | None] | None = None,
    stress_periods: dict | None = None,
    min_observations: int = 24,
    rolling_window: int = 12,
    downside_quantile: float = 0.2,
    shrinkage_min_observations: int = 24,
) -> dict:
    asset_ids = [asset_id for asset_id, weight in weights.items() if weight > 0 and asset_id in returns_by_asset]
    # Use common aligned observations where every included asset has a return; report missingness.
    length = min((len(returns_by_asset[a]) for a in asset_ids), default=0)
    aligned = {a: [] for a in asset_ids}
    valid_indices = []
    for idx in range(length):
        vals = [returns_by_asset[a][idx] for a in asset_ids]
        if all(v is not None for v in vals):
            valid_indices.append(idx)
            for a in asset_ids:
                aligned[a].append(float(returns_by_asset[a][idx]))
    n_obs = len(valid_indices)
    missing_periods = max(0, length - n_obs)
    if n_obs < 2:
        return {
            "status": "insufficient_observations",
            "asset_ids": asset_ids,
            "n_obs": n_obs,
            "minimum_required": min_observations,
            "note": "Insufficient common observations for covariance/correlations; no stabilized covariance estimated.",
        }
    enriched = {a: [] for a in asset_ids}
    for i in range(n_obs):
        peer_mean = sum(aligned[a][i] for a in asset_ids) / len(asset_ids)
        for a in asset_ids:
            enriched[a].append((aligned[a][i], aligned[a][i] - peer_mean))
    corr_matrix = _correlation_matrix(asset_ids, [aligned[a] for a in asset_ids])
    pairs = {}
    for i, a in enumerate(asset_ids):
        for j in range(i + 1, len(asset_ids)):
            b = asset_ids[j]
            pairs[f"{a}|{b}"] = corr_matrix[i][j]
    # Rolling pairwise average correlations.
    rolling = {}
    window = max(4, int(rolling_window or 12))
    if n_obs >= window:
        for i, a in enumerate(asset_ids):
            for j in range(i + 1, len(asset_ids)):
                b = asset_ids[j]
                series = []
                for end_idx in range(window, n_obs + 1):
                    xs = [aligned[a][k] for k in range(end_idx - window, end_idx)]
                    ys = [aligned[b][k] for k in range(end_idx - window, end_idx)]
                    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
                    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
                    vx = sum((x - mx) ** 2 for x in xs)
                    vy = sum((y - my) ** 2 for y in ys)
                    series.append(cov / math.sqrt(vx * vy) if vx > 0 and vy > 0 else None)
                rolling[f"{a}|{b}"] = series
    # Downside correlation (observations where portfolio-weighted or benchmark return is in worst quantile).
    portfolio_returns = [sum(weights.get(a, 0.0) * aligned[a][i] for a in asset_ids) for i in range(n_obs)]
    threshold_idx = max(0, math.floor(downside_quantile * (n_obs - 1)))
    threshold = sorted(portfolio_returns)[threshold_idx]
    downside_indices = [i for i, r in enumerate(portfolio_returns) if r <= threshold]
    downside_corr = _correlation_matrix(asset_ids, [[aligned[a][i] for i in downside_indices] for a in asset_ids]) if len(downside_indices) >= 4 else None
    stress = {}
    for stress_name, window_def in (stress_periods or {}).items():
        start = _parse_date(window_def.get("start"))
        end = _parse_date(window_def.get("end"))
        idxs = []
        if dates and start and end:
            # dates list indexes returns from 1..len(dates)-1; i-th return date is dates[i+1]
            for i in range(n_obs):
                # valid_indices maps to original return index
                orig_idx = valid_indices[i]
                ret_date = _parse_date(dates[orig_idx + 1]) if orig_idx + 1 < len(dates) else None
                if ret_date and start <= ret_date <= end:
                    idxs.append(i)
        if len(idxs) >= 4:
            scorr = _correlation_matrix(asset_ids, [[aligned[a][i] for i in idxs] for a in asset_ids])
            stress[stress_name] = {
                "observations": len(idxs),
                "matrix": scorr,
                "pairs": {f"{asset_ids[i]}|{asset_ids[j]}": scorr[i][j] for i in range(len(asset_ids)) for j in range(i + 1, len(asset_ids))},
            }
        else:
            stress[stress_name] = {"observations": len(idxs), "status": "insufficient_stress_observations"}
    stabilized = None
    risk_contrib = None
    if n_obs >= shrinkage_min_observations and len(asset_ids) >= 1:
        means = [sum(aligned[a]) / n_obs for a in asset_ids]
        sample_cov = [[0.0] * len(asset_ids) for _ in asset_ids]
        for i, a in enumerate(asset_ids):
            for j, b in enumerate(asset_ids):
                sample_cov[i][j] = sum((aligned[a][k] - means[i]) * (aligned[b][k] - means[j]) for k in range(n_obs)) / (n_obs - 1)
        # Noise-scaled constant-correlation shrinkage: off-diagonal covariance moves toward the average
        # sample correlation while diagonal variances are preserved. Perfectly correlated/anti-correlated
        # inputs retain their correlation structure; noisy matrices are stabilized.
        intensity = min(0.9, max(0.0, len(asset_ids) / float(n_obs)))
        off_diag_corrs = []
        for i in range(len(asset_ids)):
            for j in range(i + 1, len(asset_ids)):
                denom = math.sqrt(sample_cov[i][i] * sample_cov[j][j])
                if denom > 0:
                    off_diag_corrs.append(sample_cov[i][j] / denom)
        avg_corr = sum(off_diag_corrs) / len(off_diag_corrs) if off_diag_corrs else 0.0
        shrunk = [[0.0] * len(asset_ids) for _ in asset_ids]
        for i in range(len(asset_ids)):
            for j in range(len(asset_ids)):
                if i == j:
                    shrunk[i][j] = sample_cov[i][i]
                else:
                    target = avg_corr * math.sqrt(max(0.0, sample_cov[i][i]) * max(0.0, sample_cov[j][j]))
                    shrunk[i][j] = (1.0 - intensity) * sample_cov[i][j] + intensity * target
        cov = shrunk
        weights_vec = [weights[a] for a in asset_ids]
        portfolio_var = sum(weights_vec[i] * weights_vec[j] * cov[i][j] for i in range(len(asset_ids)) for j in range(len(asset_ids)))
        portfolio_vol = math.sqrt(max(0.0, portfolio_var))
        marginal = []
        component = []
        for i in range(len(asset_ids)):
            sigma_iw = sum(cov[i][j] * weights_vec[j] for j in range(len(asset_ids)))
            mcr = sigma_iw / portfolio_vol if portfolio_vol > 0 else 0.0
            marginal.append(mcr)
            component.append(weights_vec[i] * mcr)
        pct_contrib = [(c / portfolio_vol) if portfolio_vol > 0 else 0.0 for c in component]
        avg_vol = sum(weights_vec[i] * math.sqrt(max(0.0, cov[i][i])) for i in range(len(asset_ids)))
        diversification_ratio = avg_vol / portfolio_vol if portfolio_vol > 0 else None
        effective_n = 1.0 / sum(p * p for p in pct_contrib) if any(pct_contrib) else None
        stabilized = {
            "method": "noise_scaled_constant_correlation_shrinkage",
            "average_sample_correlation": avg_corr,
            "shrinkage_intensity": intensity,
            "sample_covariance": sample_cov,
            "stabilized_covariance": cov,
            "portfolio_volatility_periodic": portfolio_vol,
            "portfolio_volatility_annualized": portfolio_vol * math.sqrt(12.0),
            "weights": weights_vec,
            "marginal_risk_contribution": marginal,
            "component_risk_contribution": component,
            "component_risk_pct": pct_contrib,
            "component_reconciliation_sum": sum(pct_contrib),
            "diversification_ratio": diversification_ratio,
            "effective_number_of_bets": effective_n,
            "concentration_risk_hhi": sum(p * p for p in pct_contrib),
        }
        # If hedge/negative component exists due negative covariance, normalization is still signed; report.
        risk_contrib = stabilized
    # Identify pairs with largest correlation increase in stress windows.
    diversification_breakdown = []
    for stress_name, stress_data in stress.items():
        if not stress_data.get("pairs"):
            continue
        increases = []
        for pair, value in stress_data["pairs"].items():
            base_value = pairs.get(pair)
            if value is not None and base_value is not None:
                increases.append({"pair": pair, "full_sample_correlation": base_value, "stress_correlation": value, "increase": value - base_value})
        increases.sort(key=lambda row: row["increase"], reverse=True)
        diversification_breakdown.append({"stress_period": stress_name, "largest_correlation_increases": increases[:5]})
    return {
        "status": "ok" if n_obs >= min_observations else "insufficient_observations",
        "asset_ids": asset_ids,
        "n_obs": n_obs,
        "missing_periods": missing_periods,
        "minimum_required": int(min_observations),
        "dof_adjusted_minimum": int(min_observations),
        "correlation_matrix": corr_matrix,
        "pairwise_correlations": pairs,
        "rolling_correlations": rolling,
        "downside_observations": len(downside_indices),
        "downside_threshold": threshold,
        "downside_correlation_matrix": downside_corr,
        "stress_correlations": stress,
        "diversification_breakdown_in_stress": diversification_breakdown,
        "stabilized_covariance": stabilized,
        "risk_contributions": risk_contrib,
        "effective_diversification": {
            "diversification_ratio": stabilized.get("diversification_ratio") if stabilized else None,
            "effective_number_of_bets": stabilized.get("effective_number_of_bets") if stabilized else None,
            "risk_concentration_hhi": stabilized.get("concentration_risk_hhi") if stabilized else None,
        },
        "note": "Correlations, downside correlations and stabilized covariance require sufficient common historical observations; missing/stale observations are reported and unstable covariance is not estimated when below the minimum.",
    }


def asset_class_risk_profile(position: dict, market_data: dict) -> dict:
    meta_map = market_data.get("instrument_metadata") or {}
    meta = meta_map.get(position.get("listing_id")) or meta_map.get(position.get("instrument_id")) or meta_map.get(position.get("symbol")) or {}
    asset_class = normalize_asset_class(position.get("asset_class"), meta)
    profile = {
        "asset_class": asset_class,
        "risk_treatment": {
            "equity": "market_beta_and_idiosyncratic_equity_risk",
            "equity_etf": "lookthrough_equity_market_risk_with_fund_overlap",
            "fund": "lookthrough_or_proxy_fund_risk_with_unmapped_residual",
            "government_bond": "duration_convexity_rates_credit_currency_reinvestment",
            "corporate_bond": "duration_convexity_credit_spread_rates_currency_refinancing",
            "short_duration": "limited_duration_rate_credit_reinvestment",
            "money_market": "nominal_preservation_counterparty_liquidity_inflation_currency",
            "overnight_rate_etf": "overnight_rate_reset_counterparty_liquidity_inflation",
            "cash": "nominal_preservation_counterparty_inflation_currency",
            "physical_precious_metal": "physical_spot_vault_custody_liquidity_no_yield",
            "listed_precious_metal": "listed_gold_price_premium_counterparty_liquidity",
            "crypto": "continuous_trading_extreme_drawdown_custody_liquidity",
            "reit": "real_estate_credit_rates_occupancy_liquidity",
            "default": "unclassified_asset_risk_unresolved",
        }.get(asset_class, "unclassified_asset_risk_unresolved"),
        "data_gaps": [],
        "fixed_income": None,
        "precious_metals": None,
        "crypto": None,
        "cash": None,
    }
    if asset_class in {"government_bond", "corporate_bond", "short_duration"}:
        duration = meta.get("duration")
        convexity = meta.get("convexity")
        credit_spread = meta.get("credit_spread")
        if duration is None:
            profile["data_gaps"].append("duration_missing")
        if asset_class == "corporate_bond" and credit_spread is None:
            profile["data_gaps"].append("credit_spread_missing")
        profile["fixed_income"] = {
            "duration": duration,
            "convexity": convexity if convexity is not None else 0.0,
            "credit_spread": credit_spread,
            "maturity": meta.get("maturity"),
            "coupon": meta.get("coupon"),
            "issuer_type": meta.get("issuer_type"),
            "rating": meta.get("rating"),
            "currency": meta.get("currency") or position.get("currency"),
            "refinancing_risk": meta.get("refinancing_risk", "unknown"),
            "reinvestment_risk": meta.get("reinvestment_risk", "unknown"),
        }
    if asset_class in {"physical_precious_metal", "listed_precious_metal"}:
        form = meta.get("precious_metal_form") or ("physical" if asset_class == "physical_precious_metal" else "financial")
        profile["precious_metals"] = {
            "metal": meta.get("metal") or position.get("symbol"),
            "form": form,
            "physical_holding": form == "physical",
            "mining_company": form == "miner",
            "custody": meta.get("custody") or ("allocated_vault" if form == "physical" else meta.get("custodian")),
            "yield": 0.0 if form != "miner" else None,
        }
    if asset_class == "crypto":
        profile["crypto"] = {
            "continuous_trading": bool(meta.get("continuous_trading", True)),
            "custody": meta.get("custody") or ("self_custody" if position.get("external_asset") else "custodial_exchange"),
            "extreme_drawdown_risk": True,
            "liquidity_24_7": bool(meta.get("continuous_trading", True)),
            "custody_risk_flag": meta.get("custody_risk", "elevated_self_custody" if position.get("external_asset") else "exchange_counterparty"),
        }
    if asset_class in {"cash", "money_market", "short_duration", "overnight_rate_etf"}:
        profile["cash"] = {
            "nominal_preservation": asset_class == "cash" or bool(meta.get("nominal_preservation", True)),
            "counterparty": meta.get("counterparty") or meta.get("issuer_type") or "broker/custodian",
            "inflation_erosion_exposure": True,
            "currency": meta.get("currency") or position.get("currency"),
        }
    return profile


def _xirr(cashflows: list[tuple[date, float]]) -> float | None:
    if len(cashflows) < 2:
        return None
    flows = sorted(cashflows, key=lambda item: item[0])
    if not any(amount > 0 for _, amount in flows) or not any(amount < 0 for _, amount in flows):
        return None
    start = flows[0][0]

    def npv(rate: float) -> float:
        return sum(amount / ((1.0 + rate) ** ((on_date - start).days / 365.0)) for on_date, amount in flows)

    low, high = -0.9999, 10.0
    f_low, f_high = npv(low), npv(high)
    if f_low * f_high > 0:
        for candidate in (0.0, -0.5, 0.2, 0.5, 1.0, 2.0, 5.0):
            value = npv(candidate)
            if value == 0:
                return candidate
            if value * f_low < 0:
                high = candidate
                f_high = value
                break
            low, f_low = candidate, value
        else:
            return None
    for _ in range(200):
        mid = (low + high) / 2.0
        f_mid = npv(mid)
        if abs(f_mid) < 1e-8 or (high - low) < 1e-9:
            return mid
        if f_low * f_mid <= 0:
            high, f_high = mid, f_mid
        else:
            low, f_low = mid, f_mid
    return (low + high) / 2.0


def performance_analysis(
    portfolio: dict,
    computed: dict,
    market_data: dict,
    *,
    as_of: date | None = None,
    config: dict | None = None,
) -> dict:
    cfg = {**DEFAULT_RISK_CONFIG, **(config or {})}
    as_of = as_of or _parse_date(computed.get("as_of")) or date.today()
    base_currency = str(computed.get("base_currency") or "EUR").upper()
    snapshots = portfolio.get("snapshots") or []
    snapshot_dates = sorted({d for s in snapshots for d in [_parse_date(s.get("statement_date"))] if d})
    transactions = portfolio.get("transactions") or []
    # External flows and income/fee events from transaction history.
    flows = []
    dividends = 0.0
    fees = 0.0
    financing = 0.0
    realized_gains = 0.0
    for tx in transactions:
        tx_type = str(tx.get("type") or "").lower()
        tx_date = _parse_date(tx.get("trade_date") or tx.get("date"))
        amount = float(tx.get("amount") or 0.0)
        currency = str(tx.get("currency") or base_currency).upper()
        fx_rate, _ = _fx_rate_on_or_before(market_data, currency, base_currency, tx_date) if tx_date else (1.0, None)
        amount_base = amount * fx_rate if fx_rate is not None else None
        if tx_date is None or amount_base is None:
            continue
        if tx_type in {"deposit", "contribution"}:
            flows.append({"date": tx_date, "amount": abs(amount_base), "type": "contribution", "currency": currency, "amount_local": amount})
        elif tx_type in {"withdrawal", "distribution_out"}:
            flows.append({"date": tx_date, "amount": -abs(amount_base), "type": "withdrawal", "currency": currency, "amount_local": amount})
        elif tx_type in {"dividend", "distribution", "interest"}:
            dividends += amount_base
        elif tx_type in {"fee", "commission"}:
            fees += abs(amount_base)
        elif tx_type in {"financing", "margin_interest", "borrow_fee"}:
            financing += abs(amount_base)
        elif tx_type == "sell":
            realized_gains += float(tx.get("realized_pnl") or tx.get("realized_equity") or 0.0) * (fx_rate or 1.0)
    unrealized = sum(float(row.get("unrealized_pnl_base") or 0.0) for row in computed.get("positions") or [])
    # Determine actual historical reconstruction availability: at least two distinct snapshot dates covering the period.
    snapshot_span_days = (snapshot_dates[-1] - snapshot_dates[0]).days if len(snapshot_dates) >= 2 else 0
    actual_history = len(snapshot_dates) >= 2 and (snapshot_span_days >= 365 or len(snapshot_dates) >= 24)
    benchmark_rows = (market_data.get("benchmark") or {}).get("series") or []
    all_benchmark_dates = [_parse_date(row.get("date")) for row in benchmark_rows if _parse_date(row.get("date")) and _parse_date(row.get("date")) <= as_of]
    start_default = (
        max(snapshot_dates[0], all_benchmark_dates[0])
        if snapshot_dates and all_benchmark_dates
        else (snapshot_dates[0] if snapshot_dates else (all_benchmark_dates[0] if all_benchmark_dates else None))
    )
    if actual_history and start_default:
        dates = _benchmark_dates(market_data, start_default, as_of)
    elif all_benchmark_dates:
        dates = _benchmark_dates(market_data, all_benchmark_dates[0], as_of)
    else:
        dates = []
    if len(dates) < 2:
        return {
            "status": "insufficient_history",
            "actual_history": False,
            "hypothetical_current_holdings": True,
            "limitation": "No usable historical snapshot/market-price history; actual portfolio performance cannot be reconstructed.",
            "dividends_base": dividends,
            "fees_base": fees,
            "financing_costs_base": financing,
            "realized_gains_base": realized_gains,
            "unrealized_gains_base": unrealized,
        }
    # Limit to observation window if configured.
    window = int(cfg.get("observation_window") or 60)
    if len(dates) > window:
        dates = dates[-window:]
    navs = []
    nav_dates = []
    if actual_history:
        actual_start = max(snapshot_dates[0], dates[0])
        filtered = [d for d in dates if d >= actual_start]
        for on_date in filtered:
            try:
                state_computed = compute_portfolio(portfolio, as_of=on_date, analysis_results=None, market_data=market_data)
                nav = (state_computed.get("totals") or {}).get("total_net_assets")
                if nav is not None:
                    navs.append(float(nav))
                    nav_dates.append(on_date)
            except (ValidationError, KeyError, ValueError, OSError):
                continue
    if actual_history and len(nav_dates) >= 2:
        actual = True
        # TWR with external flows assumed at period end when intra-period flow timing is unavailable.
        twr = 1.0
        period_returns = []
        external_flows_in_period = []
        for idx in range(1, len(nav_dates)):
            start_nav = navs[idx - 1]
            end_nav = navs[idx]
            period_flow = sum(flow["amount"] for flow in flows if nav_dates[idx - 1] < flow["date"] <= nav_dates[idx])
            external_flows_in_period.append(period_flow)
            period_return = None if start_nav <= 0 else (end_nav - period_flow) / start_nav - 1.0
            period_returns.append(period_return)
            if period_return is not None:
                twr *= 1.0 + period_return
        twr_value = twr - 1.0
        xirr_flows = [(nav_dates[0], -navs[0])] + [(flow["date"], flow["amount"]) for flow in flows if nav_dates[0] < flow["date"] <= nav_dates[-1]] + [(nav_dates[-1], navs[-1])]
        mwr = _xirr(xirr_flows)
        nav_series = navs
        nav_dates_out = nav_dates
        flow_timing_assumption = "external cash flows assumed at period end for TWR because intra-period daily valuations are unavailable; MWR/XIRR uses dated transaction flows"
        limitation = "Actual historical performance reconstructed from imported statement snapshots and dated transactions; intra-period flow timing approximated at period end for TWR."
    else:
        actual = False
        panel = _asset_return_panel(computed, market_data, as_of, cfg)
        # Hypothetical current holdings across available market dates.
        panel_dates = [_parse_date(d) for d in (panel.get("dates") or [])]
        usable = [i for i, d in enumerate(panel_dates) if d and d >= dates[0] and d <= as_of]
        if len(usable) < 2:
            return {
                "status": "insufficient_history",
                "actual_history": False,
                "hypothetical_current_holdings": True,
                "limitation": "Insufficient historical market-price coverage for the current holdings; actual and hypothetical performance are not reported as reliable.",
                "dividends_base": dividends,
                "fees_base": fees,
                "financing_costs_base": financing,
                "realized_gains_base": realized_gains,
                "unrealized_gains_base": unrealized,
            }
        returns_weighted = []
        weights = panel["weights"]
        for idx in range(1, len(usable)):
            r, _weight_covered, _missing = _weighted_return(panel["returns"], weights, usable[idx])
            returns_weighted.append(r)
        period_returns = returns_weighted
        value = 1.0
        for r in period_returns:
            if r is not None:
                value *= 1.0 + r
        twr_value = value - 1.0
        mwr = _xirr([(dates[0], -1.0), (dates[-1], value)])
        nav_series = None
        nav_dates_out = []
        flow_timing_assumption = "hypothetical current holdings weighted by current portfolio weights; external flows not applicable"
        limitation = (
            "Hypothetical historical performance of today's holdings, not actual historical portfolio performance; imported statement snapshot history is insufficient for actual path reconstruction."
        )
    # Build normalized period return list matching dates length-1.
    if actual:
        aligned_dates = nav_dates_out
        portfolio_returns = [r if r is not None else 0.0 for r in period_returns]
    else:
        aligned_dates = [d for d in panel_dates[usable[0] : usable[-1] + 1]]
        portfolio_returns = []
        for idx in range(1, len(usable)):
            r, _covered, _missing = _weighted_return(panel["returns"], weights, usable[idx])
            portfolio_returns.append(float(r) if r is not None else 0.0)
    dates_iso = [d.isoformat() for d in aligned_dates]
    benchmark_rets = _benchmark_returns(market_data, dates_iso, base_currency)
    benchmark_clean = [float(r) for r in benchmark_rets if r is not None]
    risk_free = _risk_free_monthly(market_data, dates_iso, cfg, base_currency)
    risk = calculate_risk_metrics(
        portfolio_returns,
        benchmark_returns=benchmark_rets[-len(portfolio_returns) :] if len(benchmark_clean) >= len(portfolio_returns) else None,
        risk_free_returns=risk_free[-len(portfolio_returns) :],
        confidence_level=float(cfg.get("confidence_level") or 0.95),
        periods_per_year=int(cfg.get("periods_per_year") or 12),
        min_observations=int(cfg.get("min_observations") or 24),
        rolling_window=int(cfg.get("rolling_window") or 12),
        downside_threshold=float(cfg.get("downside_threshold") or 0.0),
    )
    bench_cum = 1.0
    for r in benchmark_clean[-len(portfolio_returns) :]:
        bench_cum *= 1.0 + r
    benchmark_total_return = bench_cum - 1.0 if benchmark_clean else None
    # Local-currency vs base-currency and FX contribution.
    local_returns = []
    weights = _asset_return_panel(computed, market_data, as_of, cfg).get("weights", {})
    panel = _asset_return_panel(computed, market_data, as_of, cfg)
    for idx in range(len(portfolio_returns)):
        weighted_local = 0.0
        weight_sum = 0.0
        for asset in panel.get("assets") or []:
            asset_weight = float(asset.get("weight") or 0.0)
            if asset_weight <= 0 or asset["asset_id"] not in weights:
                continue
            series = panel["returns"].get(asset["asset_id"]) or []
            if idx < len(series) and series[idx] is not None:
                weighted_local += asset_weight * float(series[idx])
                weight_sum += asset_weight
        local_returns.append(weighted_local / weight_sum if weight_sum > 0 else 0.0)
    local_cum = 1.0
    for r in local_returns:
        local_cum *= 1.0 + r
    local_total = local_cum - 1.0
    fx_contrib = (1.0 + twr_value) / (1.0 + local_total) - 1.0 if (1.0 + local_total) != 0 else None
    return {
        "status": "ok" if risk.get("status") == "ok" else risk.get("status"),
        "actual_history": actual,
        "hypothetical_current_holdings": not actual,
        "limitation": limitation,
        "flow_timing_assumption": flow_timing_assumption,
        "period_start": aligned_dates[0].isoformat() if aligned_dates else None,
        "period_end": aligned_dates[-1].isoformat() if aligned_dates else None,
        "nav_series": [{"date": d.isoformat(), "nav_base": v} for d, v in zip(nav_dates_out, nav_series, strict=False)] if actual else None,
        "period_returns": portfolio_returns,
        "benchmark_returns": benchmark_rets[-len(portfolio_returns) :] if len(benchmark_clean) >= len(portfolio_returns) else benchmark_rets,
        "risk_free_returns": risk_free[-len(portfolio_returns) :],
        "time_weighted_return": twr_value,
        "money_weighted_return_xirr": mwr,
        "xirr_cashflows": [{"date": d.isoformat(), "amount": a} for d, a in xirr_flows] if actual else None,
        "realized_gains_base": realized_gains,
        "unrealized_gains_base": unrealized,
        "dividends_and_distributions_base": dividends,
        "fees_base": fees,
        "financing_costs_base": financing,
        "capital_contributions_base": sum(flow["amount"] for flow in flows if flow["amount"] > 0),
        "capital_withdrawals_base": sum(flow["amount"] for flow in flows if flow["amount"] < 0),
        "capital_flows": [{"date": flow["date"].isoformat(), "amount": flow["amount"], "type": flow["type"]} for flow in flows],
        "local_currency_total_return": local_total,
        "base_currency_total_return": twr_value,
        "fx_contribution": fx_contrib,
        "benchmark_total_return": benchmark_total_return,
        "excess_return_vs_benchmark": (twr_value - benchmark_total_return) if benchmark_total_return is not None else None,
        "performance_basis": "actual_historical_portfolio" if actual else "hypothetical_historical_performance_of_current_holdings",
        "risk": risk,
        "coverage": {
            "snapshot_dates": [d.isoformat() for d in snapshot_dates],
            "observations": len(portfolio_returns),
            "minimum_required": int(cfg.get("min_observations") or 24),
            "benchmark_available_observations": len(benchmark_clean),
            "risk_free_observations": len(risk_free),
        },
    }


def market_risk_correlation_analysis(
    computed: dict,
    market_data: dict,
    *,
    as_of: date | None = None,
    config: dict | None = None,
) -> dict:
    cfg = {**DEFAULT_RISK_CONFIG, **(config or {})}
    as_of = as_of or _parse_date(computed.get("as_of")) or date.today()
    panel = _asset_return_panel(computed, market_data, as_of, cfg)
    dates = panel["dates"]
    weights = panel["weights"]
    returns_by_asset = {}
    for asset in panel["assets"]:
        asset_id = asset["asset_id"]
        weight = weights.get(asset_id, 0.0)
        if weight <= 0:
            continue
        asset_returns = panel["returns"].get(asset_id) or []
        # For covariance/correlation, assets with missing history should not get artificial constant zero returns; report and exclude unless cash-like.
        coverage = (panel["coverage"].get("assets") or {}).get(asset_id) or {}
        if coverage.get("status") == "missing_price_history":
            coverage["excluded_from_covariance"] = True
            continue
        returns_by_asset[asset_id] = asset_returns
    weights_for_corr = {asset_id: weight for asset_id, weight in weights.items() if asset_id in returns_by_asset}
    total_weight = sum(weights_for_corr.values())
    if total_weight > 0:
        weights_for_corr = {k: v / total_weight for k, v in weights_for_corr.items()}
    benchmark_rets = _benchmark_returns(market_data, dates, panel["base_currency"])
    stress_periods = market_data.get("stress_periods") or {}
    corr = correlation_and_diversification_analysis(
        returns_by_asset,
        weights_for_corr,
        dates=dates,
        benchmark_returns=benchmark_rets,
        stress_periods=stress_periods,
        min_observations=int(cfg.get("min_observations") or 24),
        rolling_window=int(cfg.get("rolling_window") or 12),
        shrinkage_min_observations=int(cfg.get("covariance_min_observations") or 24),
    )
    # Risk-free/benchmark info and sample diagnostics.
    corr["benchmark"] = {
        "id": (market_data.get("benchmark") or {}).get("id"),
        "name": (market_data.get("benchmark") or {}).get("name"),
        "currency": (market_data.get("benchmark") or {}).get("currency") or panel["base_currency"],
    }
    corr["risk_free"] = {
        "id": (market_data.get("risk_free") or {}).get("id"),
        "name": (market_data.get("risk_free") or {}).get("name"),
        "currency": (market_data.get("risk_free") or {}).get("currency") or panel["base_currency"],
    }
    corr["coverage"] = panel["coverage"]
    corr["assets"] = [{k: v for k, v in asset.items() if k != "price_rows"} for asset in panel["assets"]]
    corr["excluded_weight"] = max(0.0, 1.0 - total_weight)
    corr["note"] = (
        "Stabilized covariance uses noise-scaled diagonal shrinkage; risk contributions reconcile to portfolio volatility when covariance is estimated. Missing-history assets are excluded and reported rather than assigned zero risk."
    )
    return corr
