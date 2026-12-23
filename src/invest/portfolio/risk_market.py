# pylint: disable=line-too-long,too-many-lines,unused-argument,unused-variable,chained-comparison,unnecessary-comprehension,missing-function-docstring,too-many-locals,too-many-branches,too-many-statements,too-many-arguments,too-many-positional-arguments,too-many-nested-blocks,too-many-return-statements,consider-using-enumerate,consider-using-generator,disallowed-name
# ruff: noqa: E501
"""Historical market-data alignment, performance, risk metrics, correlations and asset-class risk models."""

from __future__ import annotations

import copy
import json
import math
import statistics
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


def _benchmark_dates(market_data: dict, start: date, end: date, frequency: str = "monthly") -> list[date]:
    benchmark_obj = market_data.get("benchmark") or {}
    benchmark_rows = (benchmark_obj.get("daily_series") if frequency == "daily" and benchmark_obj.get("daily_series") else benchmark_obj.get("series")) or []
    dates = []
    for row in benchmark_rows:
        row_date = _parse_date(row.get("date"))
        if row_date and start <= row_date <= end:
            dates.append(row_date)
    if not dates:
        dates = [d for d in _all_price_dates(market_data) if start <= d <= end]
    if frequency == "daily":
        return sorted(set(dates))
    # Select the last available observation in each calendar month.
    by_month = {}
    for row_date in sorted(dates):
        by_month[(row_date.year, row_date.month)] = row_date
    return [by_month[key] for key in sorted(by_month)]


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


def _series_values_for_dates(rows: list[dict], dates: list[date], *, max_stale_days: int = 45) -> tuple[list[float | None], int, int]:
    dated = []
    for row in rows or []:
        row_date = _parse_date(row.get("date"))
        if row_date is not None and row.get("close") is not None:
            dated.append((row_date, float(row["close"])))
    dated.sort(key=lambda item: item[0])
    values = []
    stale_periods = 0
    missing_periods = 0
    cursor = -1
    for on_date in dates:
        while cursor + 1 < len(dated) and dated[cursor + 1][0] <= on_date:
            cursor += 1
        if cursor < 0:
            values.append(None)
            missing_periods += 1
            continue
        row_date, price = dated[cursor]
        age = (on_date - row_date).days
        if age > max_stale_days:
            values.append(None)
            missing_periods += 1
        else:
            values.append(price)
            if age > 15:
                stale_periods += 1
    return values, stale_periods, missing_periods


def _fx_levels_for_dates(market_data: dict, currency: str, base_currency: str, dates: list[date], max_stale_days: int) -> tuple[list[float | None], int, int]:
    if currency == base_currency:
        return [1.0] * len(dates), 0, 0
    rows = (market_data.get("fx") or {}).get(currency) or []
    dated = [(d, float(row["rate"])) for row in rows for d in [_parse_date(row.get("date"))] if d is not None and row.get("rate") is not None]
    dated.sort(key=lambda item: item[0])
    values = []
    stale = 0
    missing = 0
    cursor = -1
    for on_date in dates:
        while cursor + 1 < len(dated) and dated[cursor + 1][0] <= on_date:
            cursor += 1
        if cursor < 0:
            values.append(None)
            missing += 1
            continue
        row_date, rate = dated[cursor]
        age = (on_date - row_date).days
        if age > max_stale_days:
            values.append(None)
            missing += 1
        else:
            values.append(rate)
            if age > 15:
                stale += 1
    return values, stale, missing


def _asset_return_panel(computed: dict, market_data: dict, as_of: date, config: dict) -> dict:
    base_currency = str(computed.get("base_currency") or "EUR").upper()
    max_stale = int(config.get("max_stale_days") or 45)
    frequency = str(config.get("data_frequency") or "monthly").lower()
    if frequency not in {"monthly", "daily"}:
        frequency = "monthly"
    periods_per_year = int(config.get("periods_per_year") or (252 if frequency == "daily" else 12))
    positions = [row for row in computed.get("positions") or [] if float(row.get("market_value_base") or 0.0) > 0]
    total_nav = float((computed.get("totals") or {}).get("total_net_assets") or 0.0)
    holdings = {}
    for row in positions:
        key = row.get("listing_id") or row.get("instrument_id") or row.get("symbol")
        if key not in holdings:
            holdings[key] = {**row, "market_value_base": 0.0, "market_value_local": 0.0, "quantity": 0.0, "account_ids": set()}
        holdings[key]["market_value_base"] += float(row.get("market_value_base") or 0.0)
        holdings[key]["market_value_local"] += float(row.get("market_value_local") or 0.0)
        holdings[key]["quantity"] += float(row.get("quantity") or 0.0)
        if row.get("account_id"):
            holdings[key]["account_ids"].add(row.get("account_id"))
    assets = []
    meta_map = market_data.get("instrument_metadata") or {}
    for key, row in sorted(holdings.items()):
        base_meta = meta_map.get(row.get("listing_id")) or meta_map.get(row.get("instrument_id")) or meta_map.get(row.get("symbol")) or {}
        # Deterministic economic classification refines the risk asset class of listed
        # funds/ETCs that the broker reports as generic equities.
        meta = {**(base_meta or {})}
        if row.get("classification_asset_class"):
            meta.setdefault("risk_asset_class", row.get("classification_asset_class"))
            # A listed ETC tracking spot metal is a financial (listed) metal exposure, not
            # direct physical custody, whenever no explicit custody evidence exists.
            if row.get("classification_asset_class") == "listed_precious_metal":
                meta.setdefault("precious_metal_form", "financial")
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
                "account_ids": sorted(row.get("account_ids") or []),
                "metadata": meta,
                "locked": bool(row.get("locked") or row.get("restricted") or row.get("nontradable")),
                "price_rows": series,
                "price_coverage": "missing_price_history" if not series else "available",
                "is_cash": False,
            }
        )
    # Cash is split by currency: base-currency cash is nominal base principal, foreign cash retains FX risk.
    cash_by_currency = {}
    for cash in computed.get("cash_positions") or []:
        currency = str(cash.get("currency") or base_currency).upper()
        local_amount = float(cash.get("settled_amount") or 0.0) + float(cash.get("unsettled_amount") or 0.0)
        base_value = float(cash.get("settled_base") or 0.0) + float(cash.get("unsettled_base") or 0.0)
        if (local_amount > 0 or base_value > 0) and (cash.get("settled_base") is not None or cash.get("unsettled_base") is not None):
            bucket = cash_by_currency.setdefault(currency, {"local": 0.0, "base": 0.0, "accounts": set()})
            bucket["local"] += local_amount if local_amount > 0 else 0.0
            bucket["base"] += base_value
            if cash.get("account_id"):
                bucket["accounts"].add(cash.get("account_id"))
    if not cash_by_currency and float((computed.get("totals") or {}).get("total_cash") or 0.0) > 0:
        cash_value = float((computed.get("totals") or {}).get("total_cash") or 0.0)
        cash_by_currency[base_currency] = {"local": cash_value, "base": cash_value, "accounts": set()}
    for currency, bucket in sorted(cash_by_currency.items()):
        cash_value = float(bucket["base"])
        if cash_value <= 0:
            continue
        assets.append(
            {
                "asset_id": f"CASH_{currency}",
                "listing_id": None,
                "instrument_id": None,
                "issuer_id": f"cash_{currency}",
                "symbol": f"CASH_{currency}",
                "name": f"{currency} cash and deposits",
                "currency": currency,
                "asset_class": "cash",
                "cash_bucket": "base_currency_nominal_cash" if currency == base_currency else "foreign_currency_cash",
                "market_value_base": cash_value,
                "weight": (cash_value / total_nav) if total_nav else 0.0,
                "quantity": float(bucket["local"]),
                "account_ids": sorted(bucket["accounts"]),
                "metadata": {"nominal_preservation": True, "counterparty": "custodian/broker-deposit"},
                "locked": False,
                "price_rows": [],
                "price_coverage": "constant_nominal_local_fx_risk" if currency != base_currency else "constant_nominal_base_currency",
                "is_cash": True,
            }
        )

    date_candidates = _benchmark_dates(market_data, date(1990, 1, 1), as_of, frequency=frequency)
    if len(date_candidates) < 2:
        all_dates = _all_price_dates(market_data)
        date_candidates = [d for d in all_dates if d <= as_of]
    if len(date_candidates) < 2:
        return {
            "dates": [],
            "assets": [{k: v for k, v in asset.items() if k != "price_rows"} for asset in assets],
            "returns": {},
            "base_returns": {},
            "local_returns": {},
            "fx_returns": {},
            "base_currency": base_currency,
            "frequency": frequency,
            "periods_per_year": periods_per_year,
            "coverage": {"status": "insufficient_history", "observations": 0, "assets": {}},
            "weights": {asset["asset_id"]: asset["weight"] for asset in assets},
        }

    local_returns_by_asset = {}
    fx_returns_by_asset = {}
    base_returns_by_asset = {}
    coverage = {}
    for asset in assets:
        asset_id = asset["asset_id"]
        series = asset["price_rows"]
        is_cash = bool(asset.get("is_cash"))
        local_prices = None
        stale_count = 0
        missing_count = 0
        if is_cash:
            local_prices = [1.0] * len(date_candidates)
        elif not series:
            local_prices = [None] * len(date_candidates)
            missing_count = len(date_candidates)
        else:
            local_prices, stale_count, missing_count = _series_values_for_dates(series, date_candidates, max_stale_days=max_stale)
        fx_levels, fx_stale, fx_missing = _fx_levels_for_dates(market_data, asset["currency"], base_currency, date_candidates, max_stale)
        stale_count += fx_stale
        local_rets = _returns_from_prices(local_prices)
        fx_rets = _returns_from_prices(fx_levels)
        base_rets = []
        for idx in range(max(0, len(date_candidates) - 1)):
            local_r = local_rets[idx] if idx < len(local_rets) else None
            fx_r = fx_rets[idx] if idx < len(fx_rets) else None
            if local_r is None or fx_r is None:
                base_rets.append(None)
            else:
                base_rets.append((1.0 + local_r) * (1.0 + fx_r) - 1.0)
        local_valid = sum(1 for r in local_rets if r is not None)
        base_valid = sum(1 for r in base_rets if r is not None)
        fx_obs = sum(1 for level in fx_levels if level is not None)
        adjusted_flags = [bool(row.get("adjusted")) for row in series] if series else []
        price_adjusted = bool(adjusted_flags) and all(adjusted_flags)
        if is_cash and asset["currency"] == base_currency:
            status = "constant_nominal_base_cash"
            zero_vol_justification = "base_currency_nominal_principal"
        elif is_cash and asset["currency"] != base_currency:
            status = "available_fx_cash" if base_valid >= 2 else "missing_fx_history"
            zero_vol_justification = None
        elif not series:
            status = "missing_price_history"
            zero_vol_justification = None
        elif base_valid >= 2:
            status = "available"
            zero_vol_justification = None
        else:
            status = "insufficient_observations"
            zero_vol_justification = None
        coverage[asset_id] = {
            "status": status,
            "observations": base_valid,
            "local_observations": local_valid,
            "fx_observations": fx_obs,
            "stale_periods": stale_count,
            "missing_periods": missing_count + fx_missing,
            "currency_converted": asset["currency"] != base_currency,
            "price_start": series[0].get("date") if series else None,
            "price_end": series[-1].get("date") if series else None,
            "price_adjusted_for_distributions": price_adjusted,
            "return_basis": "adjusted_total_return" if price_adjusted else ("price_only" if not is_cash else "nominal_principal"),
            "zero_volatility_justification": zero_vol_justification,
            "zero_volatility_assigned": bool(is_cash and asset["currency"] == base_currency),
        }
        local_returns_by_asset[asset_id] = local_rets
        fx_returns_by_asset[asset_id] = fx_rets
        base_returns_by_asset[asset_id] = base_rets
    return {
        "dates": [d.isoformat() for d in date_candidates],
        "assets": [{k: v for k, v in asset.items() if k != "price_rows"} for asset in assets],
        "returns": base_returns_by_asset,
        "base_returns": base_returns_by_asset,
        "local_returns": local_returns_by_asset,
        "fx_returns": fx_returns_by_asset,
        "base_currency": base_currency,
        "frequency": frequency,
        "periods_per_year": periods_per_year,
        "data_classification": market_data.get("data_classification") or "unknown",
        "coverage": {
            "status": "available" if any(any(v is not None for v in rets) for rets in base_returns_by_asset.values()) else "insufficient_history",
            "observations": max(0, len(date_candidates) - 1),
            "assets": coverage,
            "frequency": frequency,
            "periods_per_year": periods_per_year,
            "stale_price_handling": f"{frequency} observations with forward-fill limited to {max_stale} days; older observations treated as missing",
            "calendar": f"{frequency} end-of-period benchmark dates; varying trading calendars aligned by date/forward-fill with missing flags",
            "price_adjusted_for_distributions_note": "Assets marked adjusted_total_return include distributions in price returns; dividend cash transactions must not be added again for those assets.",
        },
        "weights": {asset["asset_id"]: asset["weight"] for asset in assets},
    }


def _benchmark_returns(market_data: dict, dates: list[str], base_currency: str) -> list[float | None]:
    benchmark_obj = market_data.get("benchmark") or {}
    rows = benchmark_obj.get("daily_series") if benchmark_obj.get("daily_series") and len(dates) > 100 else benchmark_obj.get("series") or []
    by_date = {row["date"]: float(row["value"]) for row in rows if row.get("date")}
    aligned = []
    for date_text in dates:
        if date_text in by_date:
            aligned.append(by_date[date_text])
        else:
            prior = [row for row in rows if row.get("date") and row["date"] <= date_text]
            aligned.append(float(prior[-1]["value"]) if prior else None)
    return _returns_from_prices(aligned)


def _risk_free_returns(market_data: dict, dates: list[str], config: dict, base_currency: str, periods_per_year: int = 12) -> list[float]:
    rf_obj = market_data.get("risk_free") or {}
    periods = max(1, int(periods_per_year or 12))
    if periods >= 200 and rf_obj.get("daily_series"):
        rows = rf_obj.get("daily_series") or []
        by_date = {row["date"]: float(row["value"]) for row in rows if row.get("date")}
        aligned_levels = []
        for date_text in dates:
            if date_text in by_date:
                aligned_levels.append(by_date[date_text])
            else:
                prior = [row for row in rows if row.get("date") and row["date"] <= date_text]
                aligned_levels.append(float(prior[-1]["value"]) if prior else None)
        if all(v is not None for v in aligned_levels) and str(rf_obj.get("daily_series_kind") or "level").lower() == "level":
            return [aligned_levels[i] / aligned_levels[i - 1] - 1.0 if aligned_levels[i - 1] else 0.0 for i in range(1, len(aligned_levels))]
        if all(v is not None for v in aligned_levels):
            return [float(v) for v in aligned_levels[1:]]
    rows = rf_obj.get("series") or []
    if rows:
        by_date = {row["date"]: float(row["value"]) for row in rows if row.get("date")}
        aligned = []
        for date_text in dates:
            if date_text in by_date:
                aligned.append(by_date[date_text])
            else:
                prior = [row for row in rows if row.get("date") and row["date"] <= date_text]
                aligned.append(float(prior[-1]["value"]) if prior else None)
        if all(v is not None for v in aligned):
            labeled_return = str((market_data.get("risk_free") or {}).get("frequency") or "").lower() in {"monthly_return", "daily_return", "period_return"}
            if labeled_return:
                return [float(v) for v in aligned[1:]]
            rates = [float(v) for v in aligned]
            return [(1.0 + max(-0.5, min(0.5, rate))) ** (1.0 / periods) - 1.0 for rate in rates[1:]]
    annual = float(config.get("risk_free_annual") if config.get("risk_free_annual") is not None else 0.02)
    period_rate = (1.0 + annual) ** (1.0 / periods) - 1.0
    return [period_rate] * max(0, len(dates) - 1)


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
    min_tail_observations: int = 10,
) -> dict:
    """Calculate risk metrics with explicit confidence, alignment and tail-sample diagnostics."""
    if not 0.0 < float(confidence_level) < 1.0:
        raise ValidationError(f"confidence_level must be between 0 and 1, got {confidence_level}")
    raw = list(returns or [])
    invalid_positions = [idx for idx, value in enumerate(raw) if value is None or not math.isfinite(float(value))]
    if invalid_positions:
        return {
            "status": "missing_or_invalid_returns",
            "n_obs": 0,
            "minimum_required": int(min_observations),
            "missing_positions": invalid_positions,
            "metrics": {},
            "uncertainty": {"reason": "return series contains missing/invalid values; aligned risk metrics were not published"},
        }
    clean = [float(r) for r in raw]
    n = len(clean)
    if n < 2:
        return {
            "status": "insufficient_observations",
            "n_obs": n,
            "minimum_required": min_observations,
            "metrics": {},
            "benchmark_alignment_status": "not_evaluated_fewer_than_two_observations",
            "risk_free_alignment_status": "not_evaluated_fewer_than_two_observations",
            "uncertainty": {"reason": "fewer than two observations"},
        }
    mean_r = sum(clean) / n
    var_r = sum((r - mean_r) ** 2 for r in clean) / (n - 1)
    std_r = math.sqrt(max(0.0, var_r))
    ann_vol = std_r * math.sqrt(periods_per_year)
    downside = [min(0.0, r - downside_threshold) for r in clean]
    downside_deviation = math.sqrt(sum(v * v for v in downside) / n)
    downside_vol = downside_deviation * math.sqrt(periods_per_year)
    wealth = [1.0]
    for r in clean:
        wealth.append(wealth[-1] * (1.0 + r))
    peak = wealth[0]
    peak_idx = 0
    max_dd = 0.0
    max_dd_peak_idx = 0
    max_dd_trough_idx = 0
    dd_series = []
    for idx, value in enumerate(wealth):
        if value > peak:
            peak = value
            peak_idx = idx
        dd = value / peak - 1.0 if peak else 0.0
        dd_series.append(dd)
        if dd < max_dd:
            max_dd = dd
            max_dd_peak_idx = peak_idx
            max_dd_trough_idx = idx
    recovery_idx = None
    if max_dd < 0 and max_dd_peak_idx < len(wealth):
        peak_wealth = wealth[max_dd_peak_idx]
        for idx in range(max_dd_trough_idx, len(wealth)):
            if wealth[idx] >= peak_wealth:
                recovery_idx = idx
                break
    duration_to_trough = max_dd_trough_idx - max_dd_peak_idx
    recovery_periods = (recovery_idx - max_dd_trough_idx) if recovery_idx is not None else None
    total_drawdown_duration = (recovery_idx - max_dd_peak_idx) if recovery_idx is not None else (len(wealth) - 1 - max_dd_peak_idx)
    total_return = wealth[-1] - 1.0
    annualized_return = (1.0 + total_return) ** (periods_per_year / n) - 1.0 if total_return > -1 else -1.0
    sorted_returns = sorted(clean)
    tail_prob = 1.0 - float(confidence_level)
    percentile_idx = min(len(sorted_returns) - 1, max(0, math.floor(tail_prob * (len(sorted_returns) - 1))))
    quantile = sorted_returns[percentile_idx]
    var_hist = max(0.0, -quantile)
    tail = [r for r in sorted_returns if r <= quantile]
    cvar_hist = max(0.0, -sum(tail) / len(tail)) if tail else var_hist
    benchmark_alignment = "not_supplied"
    beta = None
    tracking_error = None
    information_ratio = None
    correlation = None
    if benchmark_returns is not None:
        if len(benchmark_returns) == n and all(v is not None and math.isfinite(float(v)) for v in benchmark_returns):
            bench = [float(v) for v in benchmark_returns]
            benchmark_alignment = "aligned"
            mean_b = sum(bench) / n
            var_b = sum((b - mean_b) ** 2 for b in bench) / (n - 1)
            cov = sum((clean[i] - mean_r) * (bench[i] - mean_b) for i in range(n)) / (n - 1)
            if var_b > 0:
                beta = cov / var_b
                correlation = cov / (std_r * math.sqrt(var_b)) if std_r > 0 else None
            active = [clean[i] - bench[i] for i in range(n)]
            active_mean = sum(active) / n
            active_var = sum((a - active_mean) ** 2 for a in active) / (n - 1)
            tracking_error = math.sqrt(max(0.0, active_var)) * math.sqrt(periods_per_year)
            information_ratio = (active_mean * periods_per_year / tracking_error) if tracking_error > 0 else None
        else:
            benchmark_alignment = f"misaligned_or_missing:expected_{n}_got_{len(benchmark_returns)}"
    risk_free_alignment = "not_supplied"
    fallback_rf = float((1.0 + 0.02) ** (1.0 / periods_per_year) - 1.0)
    if risk_free_returns is not None and len(risk_free_returns) == n and all(v is not None and math.isfinite(float(v)) for v in risk_free_returns):
        rf_aligned = [float(v) for v in risk_free_returns]
        risk_free_alignment = "aligned"
    else:
        rf_aligned = [fallback_rf] * n
        risk_free_alignment = "misaligned_or_missing:fallback_constant_2pct_annual"
    excess = [clean[i] - rf_aligned[i] for i in range(n)]
    mean_excess = sum(excess) / n
    annual_excess = mean_excess * periods_per_year
    sharpe = annual_excess / ann_vol if ann_vol > 0 else None
    sortino = annual_excess / downside_vol if downside_vol > 0 else None
    calmar = annualized_return / abs(max_dd) if max_dd < 0 else None
    rolling = []
    window = max(2, int(rolling_window or 12))
    if n >= window:
        for end_idx in range(window, n + 1):
            window_returns = clean[end_idx - window : end_idx]
            w_mean = sum(window_returns) / window
            w_var = sum((r - w_mean) ** 2 for r in window_returns) / max(1, window - 1)
            w_vol = math.sqrt(max(0.0, w_var)) * math.sqrt(periods_per_year)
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
    tail_reliable = len(tail) >= int(min_tail_observations)
    vol_se = ann_vol / math.sqrt(2.0 * n) if n > 0 else None
    status = "ok" if enough else "insufficient_observations"
    return {
        "status": status,
        "n_obs": n,
        "minimum_required": int(min_observations),
        "periods_per_year": periods_per_year,
        "period_start_index": 0,
        "period_end_index": n,
        "total_return": total_return,
        "annualized_return": annualized_return,
        "annualized_volatility": ann_vol,
        "downside_deviation_method": "target_semideviation_over_all_periods",
        "downside_volatility": downside_vol,
        "max_drawdown": max_dd,
        "drawdown_peak_index": max_dd_peak_idx,
        "drawdown_trough_index": max_dd_trough_idx,
        "drawdown_duration_to_trough_periods": duration_to_trough,
        "drawdown_recovery_periods": recovery_periods,
        "drawdown_total_duration_periods": total_drawdown_duration,
        "drawdown_duration_periods": total_drawdown_duration,
        "recovered": recovery_idx is not None,
        "drawdown_series": dd_series,
        "historical_var": var_hist,
        "var_method": "empirical_order_statistic_floor",
        "confidence_level": float(confidence_level),
        "historical_cvar_expected_shortfall": cvar_hist,
        "historical_cvar": cvar_hist,
        "cvar_publishable": bool(tail_reliable),
        "cvar_reliability": "sufficient_tail_sample" if tail_reliable else "insufficient_tail_sample",
        "beta": beta,
        "correlation_to_benchmark": correlation,
        "sharpe_ratio": sharpe,
        "sortino_ratio": sortino,
        "calmar_ratio": calmar,
        "tracking_error": tracking_error,
        "information_ratio": information_ratio,
        "benchmark_alignment_status": benchmark_alignment,
        "risk_free_alignment_status": risk_free_alignment,
        "rolling": {"window": window, "metrics": rolling},
        "uncertainty": {
            "sample_size": n,
            "sufficient_for_configured_minimum": enough,
            "volatility_standard_error_approx": vol_se,
            "confidence_level": float(confidence_level),
            "tail_threshold_quantile": quantile,
            "var_effective_tail_observation_count": len(tail),
            "min_tail_observations_for_cvar": int(min_tail_observations),
            "cvar_reliable": tail_reliable,
            "daily_observation_note": "With only a few dozen monthly observations, a 95% CVaR tail contains very few observations and is reported as unreliable rather than authoritative."
            if not tail_reliable
            else "Tail sample meets configured minimum.",
            "note": "Historical VaR/CVaR are empirical sample quantiles; small samples and missing/stale observations widen uncertainty and are not estimates of maximum loss."
            if enough
            else "Sample is below configured minimum; metrics are diagnostics only and must not be treated as authoritative.",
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


def _symmetric_eigenvalues(matrix: list[list[float]]) -> list[float]:
    """Jacobi eigenvalue iteration for symmetric covariance validation."""
    n = len(matrix)
    if n == 0:
        return []
    a = [list(map(float, row)) for row in matrix]
    for _ in range(100 * max(1, n * n)):
        p_idx, q_idx, max_val = 0, 0, 0.0
        for i in range(n):
            for j in range(i + 1, n):
                if abs(a[i][j]) > max_val:
                    max_val = abs(a[i][j])
                    p_idx, q_idx = i, j
        if max_val < 1e-13:
            break
        app, aqq, apq = a[p_idx][p_idx], a[q_idx][q_idx], a[p_idx][q_idx]
        tau = (aqq - app) / (2.0 * apq) if apq != 0 else 0.0
        t = (1.0 if tau >= 0 else -1.0) / (abs(tau) + math.sqrt(1.0 + tau * tau)) if tau != 0 else 1.0
        c = 1.0 / math.sqrt(1.0 + t * t)
        s = t * c
        for k in range(n):
            if k in (p_idx, q_idx):
                continue
            akp, akq = a[k][p_idx], a[k][q_idx]
            a[k][p_idx] = a[p_idx][k] = c * akp - s * akq
            a[k][q_idx] = a[q_idx][k] = s * akp + c * akq
        a[p_idx][p_idx] = c * c * app - 2.0 * s * c * apq + s * s * aqq
        a[q_idx][q_idx] = s * s * app + 2.0 * s * c * apq + c * c * aqq
        a[p_idx][q_idx] = a[q_idx][p_idx] = 0.0
    return sorted(a[i][i] for i in range(n))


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
    periods_per_year: int = 12,
    min_coverage_fraction: float = 0.8,
    excluded_weight_before_renormalization: float = 0.0,
) -> dict:
    asset_ids = [asset_id for asset_id, weight in weights.items() if weight > 0 and asset_id in returns_by_asset]
    coverage_ok = excluded_weight_before_renormalization <= (1.0 - float(min_coverage_fraction)) + 1e-9
    base_min = max(2, int(min_observations))
    # Pairwise complete-case alignment: each asset pair uses the observations both
    # series actually contain. Requiring every asset to share one common sample lets a
    # single short history (new listing, backfill) truncate the whole portfolio, which
    # threw away years of data and dropped the observation count to a handful.
    length = max((len(returns_by_asset[a]) for a in asset_ids), default=0)
    pair_observations: dict[str, int] = {}
    pair_corrs: dict[str, float | None] = {}
    asset_observed: dict[str, int] = {}
    for aid in asset_ids:
        asset_observed[aid] = sum(1 for r in returns_by_asset[aid] if r is not None)
    for i, a in enumerate(asset_ids):
        for j in range(i + 1, len(asset_ids)):
            b = asset_ids[j]
            series_a, series_b = returns_by_asset[a], returns_by_asset[b]
            common = min(len(series_a), len(series_b))
            xs, ys = [], []
            for k in range(common):
                if series_a[k] is not None and series_b[k] is not None:
                    xs.append(float(series_a[k]))
                    ys.append(float(series_b[k]))
            pair_observations[f"{a}|{b}"] = len(xs)
            if len(xs) >= 2:
                mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
                cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
                vx = sum((x - mx) ** 2 for x in xs)
                vy = sum((y - my) ** 2 for y in ys)
                pair_corrs[f"{a}|{b}"] = cov / math.sqrt(vx * vy) if vx > 0 and vy > 0 else None
            else:
                pair_corrs[f"{a}|{b}"] = None
    pair_counts = list(pair_observations.values())
    n_obs = int(statistics.median(pair_counts)) if pair_counts else min(asset_observed.values(), default=0)
    # Effective sample: the largest pair count shared by a majority of pairs (falls back
    # to the median), so a few thin pairs cannot drag the headline observation count down.
    if pair_counts:
        majority = [c for c in pair_counts if c >= 0.5 * max(pair_counts)]
        if majority:
            n_obs = int(statistics.median(majority))
    max_obs = max(pair_counts) if pair_counts else 0
    min_obs = min(pair_counts) if pair_counts else 0
    missing_periods = max(0, length - n_obs)
    # Only assets with enough observations enter the covariance matrix; the rest stay in
    # the pairwise correlation table but are excluded from risk contributions.
    included = [a for a in asset_ids if asset_observed[a] >= base_min and pair_counts]
    dropped = [a for a in asset_ids if a not in included]
    dropped_weight = sum(weights.get(a, 0.0) for a in dropped)
    if max_obs < 2 or not included:
        return {
            "status": "insufficient_coverage" if not coverage_ok else "insufficient_observations",
            "asset_ids": asset_ids,
            "n_obs": n_obs,
            "minimum_required": min_observations,
            "excluded_weight_before_renormalization": excluded_weight_before_renormalization,
            "min_coverage_fraction": min_coverage_fraction,
            "publishable": False,
            "note": "Insufficient common observations or portfolio coverage for covariance/correlations; no stabilized covariance estimated.",
        }
    # Correlation matrix from pairwise complete-case correlations (PSD enforced downstream).
    corr_matrix = [[1.0 if i == j else pair_corrs.get(f"{asset_ids[i]}|{asset_ids[j]}" if i < j else f"{asset_ids[j]}|{asset_ids[i]}") for j in range(len(asset_ids))] for i in range(len(asset_ids))]
    pairs = dict(pair_corrs)
    # Rolling pairwise average correlations (pairwise sample).
    rolling = {}
    window = max(4, int(rolling_window or 12))
    # Representative aligned panel for portfolio-level returns/rolling/stress windows:
    # only periods where a majority of included assets report, percentage-renormalised.
    panel_ids = included
    representative = []
    for idx in range(length):
        vals = {a: returns_by_asset[a][idx] for a in panel_ids if idx < len(returns_by_asset[a]) and returns_by_asset[a][idx] is not None}
        representative.append(vals)
    rolling = {}
    if n_obs >= window:
        for i, a in enumerate(asset_ids):
            for j in range(i + 1, len(asset_ids)):
                b = asset_ids[j]
                xs_full, ys_full = returns_by_asset[a], returns_by_asset[b]
                common = min(len(xs_full), len(ys_full))
                paired = [(k, float(xs_full[k]), float(ys_full[k])) for k in range(common) if xs_full[k] is not None and ys_full[k] is not None]
                series = []
                for end_idx in range(window, len(paired) + 1):
                    seg = paired[end_idx - window : end_idx]
                    xs = [p[1] for p in seg]
                    ys = [p[2] for p in seg]
                    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
                    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
                    vx = sum((x - mx) ** 2 for x in xs)
                    vy = sum((y - my) ** 2 for y in ys)
                    series.append(cov / math.sqrt(vx * vy) if vx > 0 and vy > 0 else None)
                rolling[f"{a}|{b}"] = series
    # Pairwise-correlation helpers now work on paired observations, not a truncated
    # all-asset panel, so short histories no longer collapse the sample.

    def _pairwise_corr(ids: list[str], keep_indices=None) -> list[list[float | None]]:
        matrix = [[1.0 if i == j else None for j in range(len(ids))] for i in range(len(ids))]
        for i, a in enumerate(ids):
            for j in range(i + 1, len(ids)):
                b = ids[j]
                sa, sb = returns_by_asset[a], returns_by_asset[b]
                common = min(len(sa), len(sb))
                xs, ys = [], []
                for k in range(common):
                    if keep_indices is not None and k not in keep_indices:
                        continue
                    if sa[k] is not None and sb[k] is not None:
                        xs.append(float(sa[k]))
                        ys.append(float(sb[k]))
                if len(xs) >= 2:
                    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
                    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
                    vx = sum((x - mx) ** 2 for x in xs)
                    vy = sum((y - my) ** 2 for y in ys)
                    matrix[i][j] = matrix[j][i] = cov / math.sqrt(vx * vy) if vx > 0 and vy > 0 else None
        return matrix

    # Representative portfolio return per period: weight renormalised over the assets
    # that actually report that period (no fabricated zero returns).
    portfolio_returns = []
    portfolio_period_coverage = []
    for idx in range(length):
        available = {a: returns_by_asset[a][idx] for a in asset_ids if idx < len(returns_by_asset[a]) and returns_by_asset[a][idx] is not None}
        wsum = sum(weights.get(a, 0.0) for a in available)
        if wsum > 0:
            portfolio_returns.append(sum(weights.get(a, 0.0) * available[a] for a in available) / wsum)
            portfolio_period_coverage.append(wsum)
        else:
            portfolio_returns.append(None)
            portfolio_period_coverage.append(0.0)
    finite_returns = [r for r in portfolio_returns if r is not None]
    threshold = None
    if len(finite_returns) >= 4:
        threshold_idx = max(0, math.floor(downside_quantile * (len(finite_returns) - 1)))
        threshold = sorted(finite_returns)[threshold_idx]
        downside_indices = {idx for idx, r in enumerate(portfolio_returns) if r is not None and r <= threshold}
        downside_corr = _pairwise_corr(asset_ids, downside_indices) if len(downside_indices) >= 4 else None
    else:
        downside_indices = set()
        downside_corr = None
    stress = {}
    for stress_name, window_def in (stress_periods or {}).items():
        start = _parse_date(window_def.get("start"))
        end = _parse_date(window_def.get("end"))
        idxs = set()
        if dates and start and end:
            for idx in range(length):
                ret_date = _parse_date(dates[idx + 1]) if idx + 1 < len(dates) else None
                if ret_date and start <= ret_date <= end:
                    idxs.add(idx)
        if len(idxs) >= 4:
            scorr = _pairwise_corr(asset_ids, idxs)
            stress[stress_name] = {
                "observations": len(idxs),
                "matrix": scorr,
                "pairs": {f"{asset_ids[i]}|{asset_ids[j]}": scorr[i][j] for i in range(len(asset_ids)) for j in range(i + 1, len(asset_ids))},
            }
        else:
            stress[stress_name] = {"observations": len(idxs), "status": "insufficient_stress_observations"}
    stabilized = None
    risk_contrib = None
    cov_ids: list[str] = []
    # Covariance requires a usable pairwise sample for every included asset and enough
    # effective observations, else it is withheld (never published on a handful of points).
    cov_min = max(2, int(shrinkage_min_observations))
    # Every asset must have at least the minimum observations of its own history AND share
    # at least that many observations with a majority of its peers, so a new/lagging history
    # cannot enter the covariance on a handful of points.
    pair_min_obs = max(2, min(cov_min, int(min_observations)))
    cov_eligible = []
    excluded_for_thin_overlap = []
    for a in asset_ids:
        if asset_observed[a] < cov_min:
            continue
        overlaps = [count for key, count in pair_observations.items() if (key.split("|")[0] == a or key.split("|")[1] == a)]
        if overlaps:
            peers = len(overlaps)
            adequate = sum(1 for c in overlaps if c >= pair_min_obs)
            if adequate < max(1, int(0.5 * peers)):
                excluded_for_thin_overlap.append(a)
                continue
        cov_eligible.append(a)
    # Combined coverage must be measured on the ORIGINAL weight basis: pre-existing
    # exclusions and covariance exclusions are not independent 80% tests of the remainder.
    total_weight = sum(w for w in weights.values() if w > 0)
    cov_weight_original = sum(weights.get(a, 0.0) for a in cov_eligible)
    combined_covered_fraction = (cov_weight_original / total_weight) if total_weight > 0 else 0.0
    combined_coverage_ok = combined_covered_fraction >= float(min_coverage_fraction) - 1e-9
    if combined_coverage_ok and n_obs >= shrinkage_min_observations and len(cov_eligible) >= 1:
        cov_ids = cov_eligible
        cov_weights = {a: weights[a] for a in cov_ids}
        cov_wsum = sum(cov_weights.values())
        if cov_wsum > 0:
            cov_weights = {a: w / cov_wsum for a, w in cov_weights.items()}
        per_asset_returns = {a: [r for r in returns_by_asset[a][: min(len(returns_by_asset[a]), length)] if r is not None] for a in cov_ids}
        means = [sum(per_asset_returns[a]) / len(per_asset_returns[a]) for a in cov_ids]
        variances = [sum((r - means[i]) ** 2 for r in per_asset_returns[a]) / max(1, len(per_asset_returns[a]) - 1) for i, a in enumerate(cov_ids)]
        sample_corr = _pairwise_corr(cov_ids)
        # A missing correlation is caused by a zero-variance (e.g. constant nominal cash)
        # series, not by its well-behaved peers. Exclude only the zero-variance assets and
        # recompute, rather than dropping every asset that happened to correlate with them.
        zero_variance = {asset for idx, asset in enumerate(cov_ids) if not variances[idx] > 0.0}
        null_assets = set(zero_variance)
        if not null_assets:
            for i in range(len(cov_ids)):
                for j in range(i + 1, len(cov_ids)):
                    if sample_corr[i][j] is None:
                        null_assets.add(cov_ids[i])
                        null_assets.add(cov_ids[j])
        if null_assets:
            excluded_for_thin_overlap = sorted(set(excluded_for_thin_overlap) | null_assets)
            cov_ids = [a for a in cov_ids if a not in null_assets]
            if cov_ids:
                cov_weights = {a: weights[a] for a in cov_ids}
                cov_wsum = sum(cov_weights.values())
                if cov_wsum > 0:
                    cov_weights = {a: w / cov_wsum for a, w in cov_weights.items()}
                per_asset_returns = {a: [r for r in returns_by_asset[a][: min(len(returns_by_asset[a]), length)] if r is not None] for a in cov_ids}
                means = [sum(per_asset_returns[a]) / len(per_asset_returns[a]) for a in cov_ids]
                variances = [sum((r - means[i]) ** 2 for r in per_asset_returns[a]) / max(1, len(per_asset_returns[a]) - 1) for i, a in enumerate(cov_ids)]
                sample_corr = _pairwise_corr(cov_ids)
    if len(cov_eligible) >= 1 and combined_coverage_ok and n_obs >= shrinkage_min_observations and cov_ids:
        off_diag_corrs = [sample_corr[i][j] for i in range(len(cov_ids)) for j in range(i + 1, len(cov_ids)) if sample_corr[i][j] is not None]
        avg_corr = sum(off_diag_corrs) / len(off_diag_corrs) if off_diag_corrs else 0.0
        feasible_lower = -1.0 / max(1, len(cov_ids) - 1) if len(cov_ids) > 1 else 0.0
        target_corr = max(feasible_lower, min(1.0, avg_corr))
        intensity = min(0.9, max(0.0, len(cov_ids) / float(max(1, n_obs))))
        sample_cov = [[variances[i] if i == j else (sample_corr[i][j] or 0.0) * math.sqrt(max(0.0, variances[i]) * max(0.0, variances[j])) for j in range(len(cov_ids))] for i in range(len(cov_ids))]
        shrunk = [
            [variances[i] if i == j else (1.0 - intensity) * sample_cov[i][j] + intensity * target_corr * math.sqrt(max(0.0, variances[i]) * max(0.0, variances[j])) for j in range(len(cov_ids))]
            for i in range(len(cov_ids))
        ]
        cov = shrunk
        eigenvalues = _symmetric_eigenvalues(cov)
        psd_enforced = False
        if eigenvalues and min(eigenvalues) < -1e-10:
            # Fall back to diagonal variances if numerical/target construction is not PSD.
            cov = [[variances[i] if i == j else 0.0 for j in range(len(cov_ids))] for i in range(len(cov_ids))]
            eigenvalues = _symmetric_eigenvalues(cov)
            psd_enforced = True
        weights_vec = [cov_weights[a] for a in cov_ids]
        portfolio_var = sum(weights_vec[i] * weights_vec[j] * cov[i][j] for i in range(len(cov_ids)) for j in range(len(cov_ids)))
        portfolio_vol = math.sqrt(max(0.0, portfolio_var))
        marginal = []
        component = []
        for i in range(len(cov_ids)):
            sigma_iw = sum(cov[i][j] * weights_vec[j] for j in range(len(cov_ids)))
            mcr = sigma_iw / portfolio_vol if portfolio_vol > 0 else 0.0
            marginal.append(mcr)
            component.append(weights_vec[i] * mcr)
        pct_contrib = [(c / portfolio_vol) if portfolio_vol > 1e-15 else None for c in component]
        avg_vol = sum(weights_vec[i] * math.sqrt(max(0.0, cov[i][i])) for i in range(len(cov_ids)))
        diversification_ratio = avg_vol / portfolio_vol if portfolio_vol > 0 else None
        valid_pct = [p for p in pct_contrib if p is not None]
        effective_n = 1.0 / sum(p * p for p in valid_pct) if valid_pct and sum(p * p for p in valid_pct) > 0 else None
        stabilized = {
            "method": "noise_scaled_constant_correlation_shrinkage",
            "asset_ids": cov_ids,
            "included_weight_renormalized": cov_wsum,
            "excluded_weight_from_covariance": round(max(0.0, 1.0 - cov_wsum / sum(weights.values())) if sum(weights.values()) else 0.0, 6),
            "excluded_assets_from_covariance": [a for a in asset_ids if a not in cov_ids],
            "average_sample_correlation": avg_corr,
            "shrinkage_intensity": intensity,
            "sample_covariance": sample_cov,
            "stabilized_covariance": cov,
            "portfolio_volatility_periodic": portfolio_vol,
            "periods_per_year": periods_per_year,
            "portfolio_volatility_annualized": portfolio_vol * math.sqrt(periods_per_year),
            "weights": weights_vec,
            "marginal_risk_contribution": marginal,
            "component_risk_contribution": component,
            "component_risk_pct": pct_contrib,
            "component_reconciliation_sum": sum(valid_pct) if valid_pct else None,
            "component_reconciliation_method": "sum(w_i * marginal_i)/portfolio_vol = 1 for signed contributions; null when portfolio volatility is effectively zero",
            "covariance_positive_semidefinite": bool(eigenvalues and min(eigenvalues) >= -1e-10),
            "min_eigenvalue": min(eigenvalues) if eigenvalues else None,
            "psd_enforced": psd_enforced,
            "diversification_ratio": diversification_ratio,
            "effective_number_of_bets": effective_n,
            "concentration_risk_hhi": sum(p * p for p in valid_pct) if valid_pct else None,
        }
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
    # Publishable only with enough effective observations AND an estimated, PSD covariance
    # that covers the configured minimum share of weight; never on a handful of points.
    cov_weight_gap = (dropped_weight / sum(weights.values())) if sum(weights.values()) else 0.0
    coverage_after_cov = coverage_ok and cov_weight_gap <= (1.0 - float(min_coverage_fraction)) + 1e-9
    status = "insufficient_coverage" if not coverage_after_cov else ("ok" if n_obs >= min_observations and stabilized is not None else "insufficient_observations")
    return {
        "status": status,
        "publishable": bool(status == "ok" and stabilized is not None and stabilized.get("covariance_positive_semidefinite")),
        "coverage_after_covariance_exclusions": coverage_after_cov,
        "excluded_weight_after_covariance_exclusions": round(max(0.0, 1.0 - combined_covered_fraction), 6),
        "covariance_combined_covered_fraction": round(combined_covered_fraction, 6),
        "covariance_excluded_for_thin_overlap": excluded_for_thin_overlap,
        "effective_observation_definition": "n_obs is the median count over the majority-overlapping pairs; it is not an all-asset common sample. See observation_range and pair_observations for the full distribution.",
        "coverage_requirement_met": coverage_ok,
        "min_coverage_fraction": min_coverage_fraction,
        "excluded_weight_before_renormalization": excluded_weight_before_renormalization,
        "asset_ids": asset_ids,
        "n_obs": n_obs,
        "missing_periods": missing_periods,
        "minimum_required": int(min_observations),
        "dof_adjusted_minimum": int(min_observations),
        "periods_per_year": periods_per_year,
        "correlation_matrix": corr_matrix,
        "pairwise_correlations": pairs,
        "rolling_correlations": rolling,
        "observations_definition": "n_obs is the median per-pair complete-case observation count; each asset pair uses only the periods both series report, so short histories do not truncate the whole portfolio.",
        "pair_observations": pair_observations,
        "observation_range": {"min": min_obs, "median": n_obs, "max": max_obs, "panel_periods": length},
        "asset_observed_observations": asset_observed,
        "covariance_eligible_assets": [a for a in asset_ids if asset_observed[a] >= max(2, int(shrinkage_min_observations))],
        "covariance_excluded_weight": round(dropped_weight, 6),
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


def xirr_solution(cashflows: list[tuple[date, float]]) -> dict:
    """Solve XIRR robustly and report no-root/multiple-root/sign-change diagnostics."""
    if len(cashflows) < 2:
        return {"status": "insufficient_cashflows", "rate": None, "roots": [], "sign_changes": 0, "note": "At least two dated cash flows are required."}
    flows = sorted(((d, float(a)) for d, a in cashflows), key=lambda item: item[0])
    signs = [1 if amount > 0 else (-1 if amount < 0 else 0) for _, amount in flows]
    sign_changes = sum(1 for i in range(1, len(signs)) if signs[i] != 0 and signs[i - 1] != 0 and signs[i] != signs[i - 1])
    if not any(a > 0 for _, a in flows) or not any(a < 0 for _, a in flows):
        return {"status": "no_sign_change", "rate": None, "roots": [], "sign_changes": 0, "note": "Cash flows do not contain both positive and negative investor amounts."}
    start_date = flows[0][0]

    def npv(rate: float) -> float:
        return sum(amount / ((1.0 + rate) ** ((on_date - start_date).days / 365.0)) for on_date, amount in flows)

    # Search transformed rate space u = ln(1+r) to cover deeply negative and large positive returns.
    grid_u = [math.log(1e-4) + i * (math.log(11.0) - math.log(1e-4)) / 1600.0 for i in range(1601)]
    roots = []
    prev_u = None
    prev_val = None
    for u in grid_u:
        rate = math.exp(u) - 1.0
        try:
            val = npv(rate)
        except (OverflowError, ZeroDivisionError):
            prev_u, prev_val = u, None
            continue
        if val == 0.0:
            roots.append(rate)
        elif prev_val is not None and prev_val * val < 0:
            lo_u, hi_u = prev_u, u
            f_lo, _f_hi = prev_val, val
            for _ in range(80):
                mid_u = (lo_u + hi_u) / 2.0
                mid_rate = math.exp(mid_u) - 1.0
                try:
                    f_mid = npv(mid_rate)
                except (OverflowError, ZeroDivisionError):
                    break
                if abs(f_mid) < 1e-10 or (hi_u - lo_u) < 1e-12:
                    lo_u = hi_u = mid_u
                    break
                if f_lo * f_mid <= 0:
                    hi_u, _f_hi = mid_u, f_mid
                else:
                    lo_u, f_lo = mid_u, f_mid
            root = math.exp((lo_u + hi_u) / 2.0) - 1.0
            roots.append(root)
        prev_u, prev_val = u, val
    unique_roots = []
    for root in sorted(roots):
        if not any(abs(root - existing) < 1e-7 for existing in unique_roots):
            unique_roots.append(root)
    if not unique_roots:
        return {"status": "no_root_found", "rate": None, "roots": [], "sign_changes": sign_changes, "note": "No real rate > -100% resolves NPV to zero within the searched domain."}
    if len(unique_roots) > 1:
        return {"status": "multiple_roots_possible", "rate": None, "roots": unique_roots, "sign_changes": sign_changes, "note": "Multiple IRR roots exist; no single XIRR is authoritative."}
    rate = unique_roots[0]
    return {
        "status": "ok",
        "rate": rate,
        "roots": unique_roots,
        "sign_changes": sign_changes,
        "npv_at_rate": npv(rate),
        "note": "Unique root found; investor cash-flow convention: contributions negative, withdrawals positive, initial NAV negative, final NAV positive.",
    }


def _weights_from_computed(state_computed: dict) -> dict[str, float]:
    nav = float((state_computed.get("totals") or {}).get("total_net_assets") or 0.0)
    if nav <= 0:
        return {}
    weights = {}
    for row in state_computed.get("positions") or []:
        value = float(row.get("market_value_base") or 0.0)
        if value <= 0:
            continue
        key = str(row.get("listing_id") or row.get("instrument_id") or row.get("symbol"))
        weights[key] = weights.get(key, 0.0) + value / nav
    for cash in state_computed.get("cash_positions") or []:
        value = float(cash.get("settled_base") or 0.0) + float(cash.get("unsettled_base") or 0.0)
        if value <= 0:
            continue
        key = f"CASH_{str(cash.get('currency') or '').upper()}"
        weights[key] = weights.get(key, 0.0) + value / nav
    return weights


def _period_events(portfolio: dict, market_data: dict, base_currency: str, start: date, end: date, issues: list) -> dict:
    """Collect period-restricted investor external flows, internal transfers and income/costs."""
    events = {
        "external_flows": [],
        "internal_transfers": [],
        "dividends_base": 0.0,
        "interest_base": 0.0,
        "fees_base": 0.0,
        "financing_base": 0.0,
        "taxes_base": 0.0,
        "realized_gains_base": 0.0,
        "unpriced_transactions": [],
        "ignored_investment_trades": 0,
        "dividend_events": [],
        "interest_events": [],
        "fee_events": [],
        "financing_events": [],
        "tax_events": [],
    }
    for tx in portfolio.get("transactions") or []:
        tx_type = str(tx.get("type") or "").strip().lower().replace("-", "_").replace(" ", "_")
        tx_date = _parse_date(tx.get("trade_date") or tx.get("date"))
        if tx_date is None or tx_date > end or (start is not None and tx_date <= start):
            continue
        currency = str(tx.get("currency") or base_currency).upper()
        fx_rate, fx_date = _fx_rate_on_or_before(market_data, currency, base_currency, tx_date)
        if fx_rate is None:
            events["unpriced_transactions"].append({"date": tx_date.isoformat(), "type": tx_type, "currency": currency, "amount": tx.get("amount"), "reason": "missing_fx_at_transaction_date"})
            issues.append(
                {
                    "severity": "warning",
                    "type": "unpriced_period_transaction",
                    "message": f"Transaction on {tx_date} in {currency} could not be converted at transaction date; excluded from base-currency cash-flow attribution.",
                }
            )
            continue
        amount_local = float(tx.get("amount") or 0.0)
        amount_base = amount_local * fx_rate
        magnitude = abs(amount_base)
        record = {
            "date": tx_date,
            "currency": currency,
            "amount_local": amount_local,
            "amount_base": amount_base,
            "fx_rate": fx_rate,
            "fx_date": fx_date.isoformat() if fx_date else None,
            "transaction_id": tx.get("transaction_id"),
            "type": tx_type,
        }
        if tx_type in {"deposit", "contribution", "cash_deposit", "wire_in"}:
            record.update({"type": "contribution", "investor_cash_flow": -magnitude, "external_flow_into_portfolio": magnitude})
            events["external_flows"].append(record)
        elif tx_type in {"withdrawal", "cash_withdrawal", "wire_out", "distribution_out"}:
            record.update({"type": "withdrawal", "investor_cash_flow": magnitude, "external_flow_into_portfolio": -magnitude})
            events["external_flows"].append(record)
        elif tx_type in {"transfer", "internal_transfer", "journal", "broker_transfer", "inter_account_transfer", "transfer_in", "transfer_out"} or "internal" in tx_type:
            record.update({"type": "internal_transfer", "investor_cash_flow": 0.0, "note": "Internal transfer between accounts/currencies is not an external investor cash flow."})
            events["internal_transfers"].append(record)
        elif tx_type in {"dividend", "distribution", "income_distribution"}:
            events["dividends_base"] += magnitude
            events["dividend_events"].append({"date": tx_date, "amount_base": magnitude})
        elif tx_type in {"interest", "interest_income"}:
            events["interest_base"] += magnitude
            events["interest_events"].append({"date": tx_date, "amount_base": magnitude})
        elif tx_type in {"fee", "commission", "custody_fee"}:
            events["fees_base"] += magnitude
            events["fee_events"].append({"date": tx_date, "amount_base": magnitude})
        elif tx_type in {"financing", "margin_interest", "borrow_fee"}:
            events["financing_base"] += magnitude
            events["financing_events"].append({"date": tx_date, "amount_base": magnitude})
        elif tx_type in {"tax", "withholding_tax", "tax_withholding"}:
            events["taxes_base"] += magnitude
            events["tax_events"].append({"date": tx_date, "amount_base": magnitude})
        elif tx_type in {"sell", "sale"}:
            realized_local = float(tx.get("realized_pnl") or tx.get("realized_equity") or 0.0)
            events["realized_gains_base"] += realized_local * fx_rate
        elif tx_type in {"buy", "purchase"}:
            events["ignored_investment_trades"] += 1
        else:
            events["ignored_investment_trades"] += 1
    return events


def _twr_modified_dietz(nav_dates: list[date], navs: list[float], external_flows: list[dict], valuation_history: list[dict] | None = None) -> dict:
    """Compute periodic TWR using pre-flow valuations when available, else Modified Dietz."""
    if len(nav_dates) != len(navs) or len(navs) < 2:
        return {"status": "insufficient_valuations", "period_returns": [], "twr": None, "method": "none"}
    # Optional exact pre-flow valuation path.
    if valuation_history:
        hist = {}
        for record in valuation_history:
            d = _parse_date(record.get("date") or record.get("as_of"))
            val = record.get("nav_base")
            if d is not None and val is not None:
                hist[d] = {"nav": float(val), "pre_flow_nav": record.get("pre_flow_nav_base")}
        for d, val in zip(nav_dates, navs, strict=False):
            hist.setdefault(d, {"nav": float(val), "pre_flow_nav": None})
        if all(flow["date"] in hist for flow in external_flows):
            sorted_dates = sorted(hist)
            start_date = nav_dates[0]
            end_date = nav_dates[-1]
            relevant = [d for d in sorted_dates if start_date <= d <= end_date]
            twr = 1.0
            period_returns = []
            base_value = hist[relevant[0]]["nav"]
            for idx in range(1, len(relevant)):
                d = relevant[idx]
                point = hist[d]
                flows_on_day = sum(flow["external_flow_into_portfolio"] for flow in external_flows if flow["date"] == d)
                pre_value = point.get("pre_flow_nav")
                if pre_value is None:
                    pre_value = point["nav"] - flows_on_day
                ret = (float(pre_value) / base_value - 1.0) if base_value > 0 else None
                period_returns.append(ret)
                if ret is not None:
                    twr *= 1.0 + ret
                base_value = point["nav"]
            return {
                "status": "ok",
                "period_returns": period_returns,
                "twr": twr - 1.0,
                "method": "exact_pre_flow_valuations",
                "flow_timing_assumption": "valuations at/immediately before external flow dates used; post-flow NAV starts the next subperiod",
                "period_end_dates": [d.isoformat() for d in relevant[1:]],
            }
    # Modified Dietz per interval between available valuations.
    twr = 1.0
    period_returns = []
    interval_details = []
    for idx in range(1, len(nav_dates)):
        start_date, end_date = nav_dates[idx - 1], nav_dates[idx]
        start_nav, end_nav = float(navs[idx - 1]), float(navs[idx])
        flows_in = [flow for flow in external_flows if start_date < flow["date"] <= end_date]
        net_flow = sum(flow["external_flow_into_portfolio"] for flow in flows_in)
        days = (end_date - start_date).days
        weighted_flows = sum(flow["external_flow_into_portfolio"] * max(0.0, min(1.0, (end_date - flow["date"]).days / days)) for flow in flows_in) if days > 0 else 0.0
        denominator = start_nav + weighted_flows
        ret = None if denominator <= 0 else (end_nav - start_nav - net_flow) / denominator
        period_returns.append(ret)
        if ret is not None:
            twr *= 1.0 + ret
        interval_details.append(
            {
                "start": start_date.isoformat(),
                "end": end_date.isoformat(),
                "start_nav": start_nav,
                "end_nav": end_nav,
                "net_external_flow_into_portfolio": net_flow,
                "weighted_flow_dietz": weighted_flows,
                "return": ret,
            }
        )
    return {
        "status": "ok",
        "period_returns": period_returns,
        "twr": twr - 1.0,
        "method": "modified_dietz_between_valuations",
        "flow_timing_assumption": "No valuation immediately before each external flow was available; Modified Dietz weights each external flow by remaining fraction of the interval. Timing/timing-error limitations apply for large mid-period flows.",
        "interval_details": interval_details,
        "period_end_dates": [d.isoformat() for d in nav_dates[1:]],
    }


HYPOTHETICAL_PERFORMANCE_DISCLOSURES = [
    "Selection bias: today's holdings are assumed held for the entire window; instruments purchased after the window start are still included for the full period, and holdings since sold are excluded.",
    "Survivorship bias: delisted, acquired or written-off instruments absent from the current portfolio are not represented, so historical returns are upward biased.",
    "Weighting methodology: current portfolio weights are held constant for every period (no history of actual position changes).",
    "Rebalancing assumption: weights are implicitly rebalanced monthly to the current mix with no trading costs, taxes or slippage.",
    "No investor cash flows: the series is a pure asset-mix simulation, not a money-weighted investor experience and not an XIRR.",
    "Look-ahead/in-sample bias: instrument selection and data acquisition happened with knowledge of recent performance.",
]


def _performance_disclosure(actual: bool, performance_classification: str) -> dict:
    """Make the basis of any performance figure explicit and machine-readable.

    Hypothetical and reconstructed histories must never be presented as realized
    investor outperformance; only a real investor history may claim it.
    """
    basis = "actual_investor_history" if performance_classification == "actual_investor_history" else performance_classification
    hypothetical = not actual
    return {
        "basis": basis,
        "hypothetical": hypothetical,
        "investor_outperformance_claim": (None if hypothetical or performance_classification != "actual_investor_history" else "eligible_from_actual_history"),
        "hypothetical_performance_disclosures": HYPOTHETICAL_PERFORMANCE_DISCLOSURES if hypothetical else [],
        "excess_return_disclaimer": (
            "Excess return is a hypothetical model result for today's holdings, not realized investor outperformance."
            if hypothetical
            else "Excess return is computed from a reconstructed portfolio with real market data and is not verified against investor broker statements."
            if performance_classification == "reconstructed_portfolio_real_market_data"
            else "Excess return is computed from actual investor history."
        ),
    }


def performance_analysis(
    portfolio: dict,
    computed: dict,
    market_data: dict,
    *,
    as_of: date | None = None,
    config: dict | None = None,
    issues: list | None = None,
) -> dict:
    cfg = {**DEFAULT_RISK_CONFIG, **(config or {})}
    as_of = as_of or _parse_date(computed.get("as_of")) or date.today()
    base_currency = str(computed.get("base_currency") or "EUR").upper()
    issues = list(issues or [])
    snapshots = portfolio.get("snapshots") or []
    snapshot_dates = sorted({d for snap in snapshots for d in [_parse_date(snap.get("statement_date"))] if d})
    snapshot_span_days = (snapshot_dates[-1] - snapshot_dates[0]).days if len(snapshot_dates) >= 2 else 0
    actual_history = len(snapshot_dates) >= 2 and (snapshot_span_days >= 365 or len(snapshot_dates) >= 24)
    benchmark_rows = (market_data.get("benchmark") or {}).get("series") or []
    benchmark_dates_all = [_parse_date(row.get("date")) for row in benchmark_rows if _parse_date(row.get("date")) and _parse_date(row.get("date")) <= as_of]
    start_default = (
        max(snapshot_dates[0], benchmark_dates_all[0])
        if snapshot_dates and benchmark_dates_all
        else (snapshot_dates[0] if snapshot_dates else (benchmark_dates_all[0] if benchmark_dates_all else None))
    )
    if actual_history and start_default:
        dates = _benchmark_dates(market_data, start_default, as_of, frequency="monthly")
    elif benchmark_dates_all:
        dates = _benchmark_dates(market_data, benchmark_dates_all[0], as_of, frequency="monthly")
    else:
        dates = []
    window = int(cfg.get("observation_window") or 60)
    if len(dates) > window:
        dates = dates[-window:]
    if len(dates) < 2:
        return {
            "status": "insufficient_history",
            "actual_history": False,
            "hypothetical_current_holdings": True,
            "performance_classification": "hypothetical_current_holdings",
            "history_classification": portfolio.get("history_classification") or "unknown",
            "data_classification": market_data.get("data_classification") or "unknown",
            "limitation": "No usable historical snapshot/market-price history; actual portfolio performance cannot be reconstructed.",
            "unrealized_gains_base": sum(float(row.get("unrealized_pnl_base") or 0.0) for row in computed.get("positions") or []),
        }
    navs = []
    nav_dates = []
    weights_by_date = {}
    if actual_history:
        actual_start = max(snapshot_dates[0], dates[0])
        for on_date in [d for d in dates if d >= actual_start]:
            try:
                state_computed = compute_portfolio(portfolio, as_of=on_date, analysis_results=None, market_data=market_data)
                nav = (state_computed.get("totals") or {}).get("total_net_assets")
                if nav is not None:
                    navs.append(float(nav))
                    nav_dates.append(on_date)
                    weights_by_date[on_date] = _weights_from_computed(state_computed)
            except (ValidationError, KeyError, ValueError, OSError):
                continue
    panel_cfg = {**cfg, "data_frequency": "monthly", "periods_per_year": 12}
    panel = _asset_return_panel(computed, market_data, as_of, panel_cfg)
    panel_dates = [_parse_date(d) for d in (panel.get("dates") or [])]
    panel_index = {d: idx for idx, d in enumerate(panel_dates)}
    if actual_history and len(nav_dates) >= 2:
        actual = True
        aligned_dates = nav_dates
        nav_start_base = navs[0]
    else:
        actual = False
        usable = [i for i, d in enumerate(panel_dates) if d and dates[0] <= d <= as_of]
        if len(usable) < 2:
            return {
                "status": "insufficient_history",
                "actual_history": False,
                "hypothetical_current_holdings": True,
                "performance_classification": "hypothetical_current_holdings",
                "limitation": "Insufficient historical market-price coverage for current holdings; actual and hypothetical performance are not reported as reliable.",
                "unrealized_gains_base": sum(float(row.get("unrealized_pnl_base") or 0.0) for row in computed.get("positions") or []),
            }
        aligned_dates = [panel_dates[i] for i in usable]
        return_indices = [i - 1 for i in usable[1:]]
        weights = panel["weights"]
        period_returns_hyp = []
        for ret_idx in return_indices:
            weighted = 0.0
            covered_weight_hyp = 0.0
            for asset_id, weight in weights.items():
                if weight <= 0:
                    continue
                series = panel["base_returns"].get(asset_id) or []
                if ret_idx < len(series) and series[ret_idx] is not None:
                    weighted += weight * float(series[ret_idx])
                    covered_weight_hyp += weight
            # Renormalise over the period's covered weight so unpriceable holdings are not
            # silently treated as zero-return; this is a priceable-subportfolio return, and
            # its original-NAV coverage is reported separately (see period weight_coverage last).
            period_returns_hyp.append((weighted / covered_weight_hyp) if covered_weight_hyp > 0 else 0.0)
        period_returns = period_returns_hyp
        twr = 1.0
        for r in period_returns:
            twr *= 1.0 + r
        twr_value = twr - 1.0
        nav_start_base = float((computed.get("totals") or {}).get("total_net_assets") or 0.0)
    period_end = aligned_dates[-1]
    events = _period_events(portfolio, market_data, base_currency, aligned_dates[0], period_end, issues)
    external_flows = events["external_flows"]
    if actual:
        twr_result = _twr_modified_dietz(aligned_dates, navs, external_flows, valuation_history=portfolio.get("valuation_history"))
        raw_period_returns = twr_result.get("period_returns") or []
        if any(r is None for r in raw_period_returns) or not raw_period_returns:
            raw_period_returns = []
            for idx in range(1, len(navs)):
                start_nav, end_nav = navs[idx - 1], navs[idx]
                raw_period_returns.append((end_nav / start_nav - 1.0) if start_nav > 0 else 0.0)
            twr_result = {**twr_result, "period_returns": raw_period_returns, "method": twr_result.get("method") or "simple_nav_return", "twr": math.prod(1.0 + r for r in raw_period_returns) - 1.0}
        period_returns = [float(r) for r in raw_period_returns]
        twr_value = float(twr_result["twr"])
        flow_timing_assumption = twr_result["flow_timing_assumption"]
        twr_method = twr_result["method"]
        limitation = "Actual historical portfolio reconstructed from imported statement snapshots and point-in-time prices/FX; " + (
            "valuations immediately before external flows were available."
            if twr_method == "exact_pre_flow_valuations"
            else "no valuation immediately before every external flow was available, so Modified Dietz flow weighting is used; timing/timing-error limitations apply."
        )
        xirr_cashflows = (
            [(aligned_dates[0], -navs[0])]
            + [(flow["date"], flow["investor_cash_flow"]) for flow in external_flows if aligned_dates[0] < flow["date"] <= aligned_dates[-1]]
            + [(aligned_dates[-1], navs[-1])]
        )
        xirr_result = xirr_solution(xirr_cashflows)
        mwr = xirr_result.get("rate")
        hypothetical_irr = None
    else:
        twr_method = "hypothetical_current_weights_period_returns"
        flow_timing_assumption = "Hypothetical current holdings weighted by current portfolio weights each period; external investor cash flows are not applicable."
        limitation = "Hypothetical historical performance of today's holdings, not actual historical portfolio performance; imported statement snapshot history is insufficient for actual path reconstruction. Current weights are held as constant monthly rebalanced weights."
        xirr_cashflows = None
        xirr_result = {
            "status": "not_applicable_hypothetical_current_holdings_no_investor_cashflows",
            "rate": None,
            "roots": [],
            "sign_changes": 0,
            "note": "MWR/XIRR requires actual dated investor cash flows; only a hypothetical holding-period IRR is reported.",
        }
        mwr = None
        hypothetical_irr = xirr_solution([(aligned_dates[0], -1.0), (aligned_dates[-1], 1.0 + twr_value)])
    # Benchmark/risk-free alignment.
    dates_iso = [d.isoformat() for d in aligned_dates]
    benchmark_rets = _benchmark_returns(market_data, dates_iso, base_currency)
    risk_free = _risk_free_returns(market_data, dates_iso, cfg, base_currency, periods_per_year=12)
    benchmark_aligned = benchmark_rets if len(benchmark_rets) == len(period_returns) else None
    risk_free_aligned = risk_free if len(risk_free) == len(period_returns) else None
    risk = calculate_risk_metrics(
        period_returns,
        benchmark_returns=benchmark_aligned,
        risk_free_returns=risk_free_aligned,
        confidence_level=float(cfg.get("confidence_level") or 0.95),
        periods_per_year=12,
        min_observations=int(cfg.get("min_observations") or 24),
        rolling_window=int(cfg.get("rolling_window") or 12),
        downside_threshold=float(cfg.get("downside_threshold") or 0.0),
        min_tail_observations=int(cfg.get("min_tail_observations") or 10),
    )
    # Attribution with historical holdings/weights for actual reconstruction and fixed current weights for hypothetical.
    attribution_periods = []
    component_sums = {
        "local_asset_performance": 0.0,
        "currency_translation": 0.0,
        "asset_fx_interaction": 0.0,
        "dividends_and_distributions": 0.0,
        "interest": 0.0,
        "fees_financing_taxes": 0.0,
        "residual_unexplained": 0.0,
    }
    coverage_weights = []
    min_coverage_fraction = float(cfg.get("min_coverage_fraction") or 0.8)
    local_portfolio_returns = []
    # Coverage is measured against the priceable portion of the portfolio: holdings with no
    # usable series at all (unresolved/delisted) cannot be covered in any period and are
    # disclosed separately instead of being counted as missing every period.
    unpriceable_ids = {asset_id for asset_id, series in (panel["local_returns"] or {}).items() if not any(v is not None for v in series)}
    priceable_weight_current = sum(weight for asset_id, weight in (panel["weights"] or {}).items() if weight > 0 and asset_id not in unpriceable_ids)
    period_priceable_weights: list[float] = []
    for idx in range(len(period_returns)):
        start_date, end_date = aligned_dates[idx], aligned_dates[idx + 1]
        start_nav = navs[idx] if actual else nav_start_base
        ret_idx = panel_index.get(end_date)
        ret_idx = ret_idx - 1 if ret_idx is not None else None
        weights = (weights_by_date.get(start_date) or {}) if actual else panel["weights"]
        # Coverage must use the priceable weight on the SAME (period) holdings basis as the
        # covered weight, not today's holdings, or a changed allocation can pass a stale gate.
        period_priceable_weight = sum(weight for asset_id, weight in weights.items() if weight > 0 and asset_id not in unpriceable_ids)
        period_priceable_weights.append(period_priceable_weight)
        local_c = fx_c = inter_c = base_c = covered_weight = 0.0
        priced_weight = adjusted_weight = 0.0
        any_adjusted = False
        if ret_idx is not None:
            for asset_id, weight in weights.items():
                if weight <= 0:
                    continue
                local_series = panel["local_returns"].get(asset_id) or []
                fx_series = panel["fx_returns"].get(asset_id) or []
                if not any(v is not None for v in local_series):
                    # Permanently unpriceable holding (unresolved/delisted): excluded from the
                    # covered-weight denominator rather than counted as missing every period.
                    continue
                if ret_idx >= len(local_series) or ret_idx >= len(fx_series):
                    continue
                lr, fr = local_series[ret_idx], fx_series[ret_idx]
                if lr is None or fr is None:
                    continue
                local_c += weight * float(lr)
                fx_c += weight * float(fr)
                inter_c += weight * float(lr) * float(fr)
                base_c += weight * ((1.0 + float(lr)) * (1.0 + float(fr)) - 1.0)
                covered_weight += weight
                asset_cov = (panel["coverage"].get("assets") or {}).get(asset_id) or {}
                asset_meta = next((a for a in panel["assets"] if a["asset_id"] == asset_id), {})
                if asset_meta.get("asset_class") != "cash":
                    priced_weight += weight
                    if asset_cov.get("price_adjusted_for_distributions"):
                        adjusted_weight += weight
                        any_adjusted = True
        period_return = period_returns[idx]
        costs = (events["fees_base"] + events["financing_base"] + events["taxes_base"]) if actual else 0.0
        costs_component = -(costs / start_nav) if start_nav > 0 else 0.0
        interest_events = [ev for ev in events.get("interest_events", []) if start_date < ev["date"] <= end_date] if actual else []
        dividend_events = [ev for ev in events.get("dividend_events", []) if start_date < ev["date"] <= end_date] if actual else []
        interest_base_period = sum(ev["amount_base"] for ev in interest_events)
        dividend_base_period = sum(ev["amount_base"] for ev in dividend_events)
        if actual and priced_weight > 0 and any_adjusted and adjusted_weight >= priced_weight - 1e-9:
            dividends_component = 0.0
            interest_component = 0.0
            distribution_mode = "embedded_in_adjusted_total_return_prices_not_added_again"
        elif actual and not any_adjusted:
            dividends_component = dividend_base_period / start_nav if start_nav > 0 else 0.0
            interest_component = interest_base_period / start_nav if start_nav > 0 else 0.0
            distribution_mode = "added_from_cash_transactions_for_unadjusted_prices"
        else:
            dividends_component = 0.0
            interest_component = 0.0
            distribution_mode = "mixed_price_basis_residual_not_double_counted"
        residual = period_return - (local_c + fx_c + inter_c + dividends_component + interest_component + costs_component)
        record = {
            "start": start_date.isoformat(),
            "end": end_date.isoformat(),
            "portfolio_return": period_return,
            "weight_coverage": covered_weight,
            "historical_weights_used": actual,
            "local_asset_performance": local_c,
            "currency_translation": fx_c,
            "asset_fx_interaction": inter_c,
            "base_asset_price_performance": base_c,
            "dividends_and_distributions": dividends_component,
            "interest": interest_component,
            "fees_financing_taxes": costs_component,
            "residual_unexplained": residual,
            "distribution_attribution_mode": distribution_mode,
            "price_adjusted_weight": adjusted_weight,
            "priced_weight": priced_weight,
        }
        attribution_periods.append(record)
        coverage_weights.append(covered_weight)
        local_portfolio_returns.append(local_c)
        for key, value in (
            ("local_asset_performance", local_c),
            ("currency_translation", fx_c),
            ("asset_fx_interaction", inter_c),
            ("dividends_and_distributions", dividends_component),
            ("interest", interest_component),
            ("fees_financing_taxes", costs_component),
            ("residual_unexplained", residual),
        ):
            component_sums[key] += value
    arithmetic_sum = sum(period_returns)
    local_compounded = math.prod(1.0 + r for r in local_portfolio_returns) - 1.0 if local_portfolio_returns else None
    coverage_ratios = [(weight / period_priceable_weights[i]) if i < len(period_priceable_weights) and period_priceable_weights[i] > 0 else weight for i, weight in enumerate(coverage_weights)]
    priceable_weight = priceable_weight_current
    coverage_min = min(coverage_ratios) if coverage_ratios else 1.0
    coverage_ok = bool(coverage_min >= min_coverage_fraction - 1e-9)
    if not coverage_ok:
        risk = {
            **risk,
            "diagnostic_status": risk.get("status"),
            "status": "insufficient_coverage",
            "publishable": False,
            "coverage_status": "below_configured_minimum",
            "min_coverage_fraction": min_coverage_fraction,
            "minimum_period_weight_coverage": coverage_min,
            "coverage_basis": "fraction of priceable portfolio weight reported each period; permanently unpriceable holdings excluded and disclosed",
            "priceable_weight": round(priceable_weight, 6),
            "unpriceable_weight": round(sum((panel["weights"] or {}).get(a, 0.0) for a in unpriceable_ids), 6),
            "unpriceable_assets": sorted(unpriceable_ids),
        }
    else:
        risk = {
            **risk,
            "publishable": bool(risk.get("status") == "ok" and coverage_ok),
            "coverage_status": "ok",
            "min_coverage_fraction": min_coverage_fraction,
            "minimum_period_weight_coverage": coverage_min,
            "coverage_basis": "fraction of priceable portfolio weight reported each period; permanently unpriceable holdings excluded and disclosed",
            "priceable_weight": round(priceable_weight, 6),
            "unpriceable_weight": round(sum((panel["weights"] or {}).get(a, 0.0) for a in unpriceable_ids), 6),
            "unpriceable_assets": sorted(unpriceable_ids),
        }
    benchmark_valid = [float(r) for r in benchmark_aligned if r is not None] if benchmark_aligned and all(r is not None for r in benchmark_aligned) else []
    benchmark_total_return = (math.prod(1.0 + r for r in benchmark_valid) - 1.0) if benchmark_valid else None
    history_classification = portfolio.get("history_classification") or ("actual_investor_history" if actual else "hypothetical_current_holdings")
    data_classification = market_data.get("data_classification") or "unknown"
    if actual:
        if history_classification == "reconstructed_reference_portfolio_real_market_data":
            performance_classification = "reconstructed_portfolio_real_market_data"
            performance_basis = "reconstructed_portfolio_real_market_data"
        elif history_classification == "synthetic_mathematical_demo" or data_classification == "synthetic_mathematical_demo":
            performance_classification = "synthetic_mathematical_reconstruction"
            performance_basis = "synthetic_mathematical_reconstruction"
        else:
            performance_classification = "actual_investor_history"
            performance_basis = "actual_historical_portfolio"
    else:
        performance_classification = "hypothetical_current_holdings"
        performance_basis = "hypothetical_historical_performance_of_current_holdings"
    return {
        "status": "ok" if risk.get("status") == "ok" else risk.get("status"),
        "actual_history": actual,
        "actual_investor_history": bool(actual and performance_classification == "actual_investor_history"),
        "hypothetical_current_holdings": not actual,
        "performance_basis": performance_basis,
        "performance_classification": performance_classification,
        "history_classification": history_classification,
        "data_classification": data_classification,
        "limitation": limitation,
        "flow_timing_assumption": flow_timing_assumption,
        "twr_method": twr_method,
        "twr_interval_details": twr_result.get("interval_details") if actual else None,
        "period_start": aligned_dates[0].isoformat(),
        "period_end": aligned_dates[-1].isoformat(),
        "nav_series": [{"date": d.isoformat(), "nav_base": v} for d, v in zip(nav_dates, navs, strict=False)] if actual else None,
        "period_end_dates": [d.isoformat() for d in aligned_dates[1:]],
        "period_returns": period_returns,
        "benchmark_returns": benchmark_aligned,
        "risk_free_returns": risk_free_aligned,
        "time_weighted_return": twr_value,
        "money_weighted_return_xirr": mwr,
        "xirr_solution": xirr_result,
        "xirr_cashflows": [{"date": d.isoformat(), "amount": a} for d, a in xirr_cashflows] if xirr_cashflows else None,
        "xirr_cashflow_convention": "investor cash flow: contributions negative, withdrawals positive, initial NAV negative, final NAV positive",
        "xirr_basis": "dated_investor_cashflows_plus_opening_and_closing_nav" if actual else "not_applicable_no_actual_investor_cashflows",
        "hypothetical_holding_period_irr": hypothetical_irr,
        "realized_gains_base": events["realized_gains_base"],
        "unrealized_gains_base": sum(float(row.get("unrealized_pnl_base") or 0.0) for row in computed.get("positions") or []),
        "dividends_and_distributions_base": events["dividends_base"],
        "interest_base": events["interest_base"],
        "fees_base": events["fees_base"],
        "financing_costs_base": events["financing_base"],
        "taxes_base": events["taxes_base"],
        "capital_contributions_base": sum(-flow["investor_cash_flow"] for flow in external_flows if flow["investor_cash_flow"] < 0),
        "capital_withdrawals_base": sum(flow["investor_cash_flow"] for flow in external_flows if flow["investor_cash_flow"] > 0),
        "net_external_flow_base": sum(flow["external_flow_into_portfolio"] for flow in external_flows),
        "capital_flows": [
            {
                "date": flow["date"].isoformat(),
                "amount": flow["investor_cash_flow"],
                "investor_cash_flow": flow["investor_cash_flow"],
                "external_flow_into_portfolio": flow["external_flow_into_portfolio"],
                "type": flow["type"],
                "currency": flow["currency"],
            }
            for flow in external_flows
        ],
        "internal_transfers_excluded": [
            {"date": flow["date"].isoformat(), "type": flow["type"], "amount_local": flow["amount_local"], "currency": flow["currency"], "reason": flow["note"]}
            for flow in events["internal_transfers"]
        ],
        "unpriced_period_transactions": events["unpriced_transactions"],
        "local_currency_total_return": local_compounded,
        "base_currency_total_return": twr_value,
        "fx_contribution": component_sums["currency_translation"] + component_sums["asset_fx_interaction"],
        "fx_contribution_compounded_difference": (twr_value - local_compounded) if local_compounded is not None else None,
        "currency_attribution": {
            "historical_weights_used": actual,
            "weight_basis": "start_of_period_historical_holdings" if actual else "current_weights_constant_monthly_rebalanced",
            "periods": attribution_periods,
            "component_sums_arithmetic": component_sums,
            "sum_of_period_returns_arithmetic": arithmetic_sum,
            "compounded_twr_return": twr_value,
            "compounding_timing_effect": twr_value - arithmetic_sum,
            "reconciliation_check": arithmetic_sum - sum(component_sums.values()),
            "local_currency_price_total_return": local_compounded,
            "fx_translation_sum": component_sums["currency_translation"],
            "asset_fx_interaction_sum": component_sums["asset_fx_interaction"],
            "fx_contribution_sum": component_sums["currency_translation"] + component_sums["asset_fx_interaction"],
            "distribution_double_count_control": "Adjusted total-return price series already include distributions; dividend/interest cash transactions are not added again for those assets. Unadjusted price series require cash distribution attribution; mixed bases leave residual unexplained.",
            "distribution_double_count_detail": {
                "cash_dividends_and_distributions_period_base": events["dividends_base"],
                "dividends_component_added_to_attribution": component_sums["dividends_and_distributions"],
                "cash_interest_period_base": events["interest_base"],
                "interest_component_added_to_attribution": component_sums["interest"],
                "any_adjusted_total_return_prices_used": any(
                    (panel.get("coverage", {}).get("assets", {}).get(aid) or {}).get("price_adjusted_for_distributions") for aid in (panel.get("weights") or {})
                ),
            },
            "note": "Decomposition is additive by period and component; compounded TWR differs from the arithmetic sum by the compounding/timing effect, shown separately. Residual captures unexplained effects.",
        },
        "benchmark_total_return": benchmark_total_return,
        "excess_return_vs_benchmark": (twr_value - benchmark_total_return) if benchmark_total_return is not None else None,
        "performance_disclosure": _performance_disclosure(actual, performance_classification),
        "risk": risk,
        "coverage": {
            "snapshot_dates": [d.isoformat() for d in snapshot_dates],
            "observations": len(period_returns),
            "minimum_required": int(cfg.get("min_observations") or 24),
            "benchmark_available_observations": len(benchmark_valid),
            "risk_free_observations": len(risk_free),
            "minimum_period_weight_coverage": coverage_min,
            "min_coverage_fraction": min_coverage_fraction,
            "coverage_requirement_met": coverage_ok,
            "excluded_weight_before_renormalization": max(0.0, 1.0 - coverage_min),
            "risk_publishable": bool(risk.get("publishable")),
            "history_classification": history_classification,
            "data_classification": data_classification,
        },
        "data_quality_issues": issues,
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
    excluded_assets = []
    for asset in panel["assets"]:
        asset_id = asset["asset_id"]
        weight = weights.get(asset_id, 0.0)
        if weight <= 0:
            continue
        asset_returns = panel["returns"].get(asset_id) or []
        coverage = (panel["coverage"].get("assets") or {}).get(asset_id) or {}
        if coverage.get("status") in {"missing_price_history", "missing_fx_history", "insufficient_observations"} or sum(1 for r in asset_returns if r is not None) < 2:
            coverage["excluded_from_covariance"] = True
            excluded_assets.append({"asset_id": asset_id, "weight": weight, "reason": coverage.get("status") or "insufficient_observations"})
            continue
        returns_by_asset[asset_id] = asset_returns
    weights_original = {asset_id: weight for asset_id, weight in weights.items() if weight > 0}
    total_weight = sum(weights_original.values())
    weights_for_corr = {asset_id: weight for asset_id, weight in weights_original.items() if asset_id in returns_by_asset}
    covered_weight = sum(weights_for_corr.values())
    excluded_weight = max(0.0, (total_weight - covered_weight) / total_weight) if total_weight else 0.0
    if covered_weight > 0:
        weights_for_corr = {k: v / covered_weight for k, v in weights_for_corr.items()}
    benchmark_rets = _benchmark_returns(market_data, dates, panel["base_currency"])
    stress_periods = market_data.get("stress_periods") or {}
    periods_per_year = int(panel.get("periods_per_year") or cfg.get("periods_per_year") or 12)
    min_coverage_fraction = float(cfg.get("min_coverage_fraction") or 0.8)
    corr = correlation_and_diversification_analysis(
        returns_by_asset,
        weights_for_corr,
        dates=dates,
        benchmark_returns=benchmark_rets,
        stress_periods=stress_periods,
        min_observations=int(cfg.get("min_observations") or 24),
        rolling_window=int(cfg.get("rolling_window") or 12),
        shrinkage_min_observations=int(cfg.get("covariance_min_observations") or 24),
        periods_per_year=periods_per_year,
        min_coverage_fraction=min_coverage_fraction,
        excluded_weight_before_renormalization=excluded_weight,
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
    corr["excluded_weight"] = excluded_weight
    corr["excluded_weight_before_renormalization"] = excluded_weight
    corr["weights_renormalized"] = bool(covered_weight > 0 and abs(covered_weight / total_weight - 1.0) > 1e-9 if total_weight else False) if total_weight else False
    corr["included_weight_before_renormalization"] = covered_weight / total_weight if total_weight else 0.0
    corr["excluded_assets"] = excluded_assets
    corr["frequency"] = panel.get("frequency")
    corr["periods_per_year"] = periods_per_year
    corr["min_coverage_fraction"] = min_coverage_fraction
    corr["data_classification"] = panel.get("data_classification")
    corr["note"] = (
        "Stabilized covariance uses noise-scaled constant-correlation shrinkage with positive-semidefinite validation; risk contributions reconcile to portfolio volatility when covariance is estimated. "
        "Missing-history assets are excluded, excluded weight is reported before renormalization, and minimum coverage gates publishing rather than silently assigning zero risk."
    )
    return corr


def current_holdings_risk_metrics(
    computed: dict,
    market_data: dict,
    *,
    as_of: date | None = None,
    config: dict | None = None,
    frequency: str = "daily",
) -> dict:
    """Compute risk metrics for current holdings using asset returns at the requested frequency."""
    cfg = {**DEFAULT_RISK_CONFIG, **(config or {})}
    as_of = as_of or _parse_date(computed.get("as_of")) or date.today()
    periods = 252 if frequency == "daily" else 12
    panel_cfg = {**cfg, "data_frequency": frequency, "periods_per_year": periods}
    panel = _asset_return_panel(computed, market_data, as_of, panel_cfg)
    weights = panel.get("weights") or {}
    dates = panel.get("dates") or []
    min_coverage = float(cfg.get("min_coverage_fraction") or 0.8)
    # Assets with no usable series (unresolved/delisted holdings) cannot contribute to a
    # return in any period. They are disclosed separately rather than being counted as
    # "missing every period", so coverage reflects the priceable portion of the portfolio.
    unpriceable = {asset_id for asset_id, weight in weights.items() if weight > 0 and not any(v is not None for v in (panel["returns"].get(asset_id) or []))}
    priceable_weight = sum(weight for asset_id, weight in weights.items() if weight > 0 and asset_id not in unpriceable)
    portfolio_returns = []
    coverages = []
    length = max(0, len(dates) - 1)
    for idx in range(length):
        weighted = 0.0
        covered = 0.0
        for asset_id, weight in weights.items():
            if weight <= 0 or asset_id in unpriceable:
                continue
            series = panel["returns"].get(asset_id) or []
            if idx < len(series) and series[idx] is not None:
                weighted += weight * float(series[idx])
                covered += weight
        if covered > 0:
            portfolio_returns.append(weighted / covered)
            # Coverage relative to the priceable portion of the portfolio.
            coverages.append(covered / priceable_weight if priceable_weight > 0 else covered)
        else:
            portfolio_returns.append(0.0)
            coverages.append(0.0)
    window = int((cfg.get("daily_observation_window") if frequency == "daily" else cfg.get("observation_window")) or cfg.get("observation_window") or 60)
    if len(portfolio_returns) > window:
        portfolio_returns = portfolio_returns[-window:]
        coverages = coverages[-window:]
    risk = calculate_risk_metrics(
        portfolio_returns,
        confidence_level=float(cfg.get("confidence_level") or 0.95),
        periods_per_year=periods,
        min_observations=int(cfg.get("min_observations") or 24),
        rolling_window=int(cfg.get("rolling_window") or (63 if frequency == "daily" else 12)),
        downside_threshold=float(cfg.get("downside_threshold") or 0.0),
        min_tail_observations=int(cfg.get("min_tail_observations") or 10),
    )
    min_cov = min(coverages) if coverages else 1.0
    coverage_ok = min_cov >= min_coverage - 1e-9
    if not coverage_ok:
        risk = {**risk, "diagnostic_status": risk.get("status"), "status": "insufficient_coverage", "publishable": False}
    else:
        risk = {**risk, "publishable": bool(risk.get("status") == "ok" and coverage_ok)}
    return {
        "status": risk.get("status"),
        "publishable": risk.get("publishable"),
        "basis": f"current_holdings_{frequency}_asset_returns_constant_weights_rebalanced",
        "frequency": frequency,
        "periods_per_year": periods,
        "n_obs": len(portfolio_returns),
        "risk": risk,
        "coverage": {
            "minimum_period_weight_coverage": min_cov,
            "coverage_basis": "fraction of priceable portfolio weight reported each period; permanently unpriceable holdings are excluded and disclosed",
            "priceable_weight": round(priceable_weight, 6),
            "unpriceable_weight": round(sum(weights[a] for a in unpriceable), 6),
            "unpriceable_assets": sorted(unpriceable),
            "min_coverage_fraction": min_coverage,
            "coverage_requirement_met": coverage_ok,
            "panel_coverage": panel.get("coverage"),
        },
        "note": "Daily/period-frequency current-holdings risk is a hypothetical model-portfolio calculation using current weights; it is separate from actual historical portfolio NAV performance.",
    }
