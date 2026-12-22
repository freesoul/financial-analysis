# ruff: noqa
"""Generate deterministic synthetic market history and a realistic diversified portfolio for M7.1 tests/demo."""

from __future__ import annotations

import json
import math
import random
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "fixtures" / "synthetic" / "portfolio"


def month_dates(start_year=1999, start_month=1, end_year=2026, end_month=12):
    dates = []
    for year in range(start_year, end_year + 1):
        for month in range(1, 13):
            if (year, month) < (start_year, start_month) or (year, month) > (end_year, end_month):
                continue
            dates.append(date(year, month, 28))
    return dates


def market_regime(d: date):
    if date(2000, 3, 1) <= d <= date(2002, 9, 30):
        return "dotcom", -0.019, 0.040
    if date(2007, 10, 1) <= d <= date(2009, 2, 28):
        return "gfc", -0.035, 0.050
    if date(2010, 4, 1) <= d <= date(2012, 6, 30):
        return "euro", -0.008, 0.032
    if d in {date(2020, 2, 28), date(2020, 3, 28)}:
        return "covid", -0.105, 0.050
    if date(2022, 1, 1) <= d <= date(2022, 9, 30):
        return "inflation", -0.021, 0.040
    return "normal", 0.0062, 0.030


def main():
    rnd = random.Random(20261222)
    dates = month_dates()
    stress_periods = {
        "dotcom_2000_2002": {"start": "2000-03-01", "end": "2002-09-30", "label": "Dot-com collapse"},
        "gfc_2007_2009": {"start": "2007-10-01", "end": "2009-02-28", "label": "Global financial crisis"},
        "euro_sovereign_2010_2012": {"start": "2010-04-01", "end": "2012-06-30", "label": "European sovereign debt crisis"},
        "covid_2020": {"start": "2020-02-01", "end": "2020-03-31", "label": "COVID crash"},
        "inflation_rates_2022": {"start": "2022-01-01", "end": "2022-09-30", "label": "2022 inflation and rate shock"},
    }
    # Benchmark and regime helper.
    bench_level = 100.0
    benchmark_series = []
    market_returns = {}
    for d in dates:
        regime, mean, vol = market_regime(d)
        if d == date(2020, 4, 28):
            r = 0.065
        else:
            r = rnd.gauss(mean, vol)
        r = max(-0.25, min(0.20, r))
        market_returns[d.isoformat()] = r
        bench_level *= 1.0 + r
        benchmark_series.append({"date": d.isoformat(), "value": round(bench_level, 4)})

    # EUR 3m risk-free annual rates.
    risk_free = []
    for d in dates:
        if d.year < 2008:
            rate = 0.032
        elif d.year <= 2014:
            rate = 0.012
        elif d.year <= 2021:
            rate = 0.002 if d.year >= 2015 else 0.008
        elif d.year <= 2023:
            rate = 0.028
        else:
            rate = 0.030
        risk_free.append({"date": d.isoformat(), "value": rate})

    # FX history: EUR per one foreign currency unit.
    fx_paths = {"USD": 0.92, "GBP": 1.16, "CHF": 1.04, "TWD": 0.0285, "JPY": 0.0067, "HKD": 0.117}
    fx = {ccy: [] for ccy in fx_paths}
    for d in dates:
        for ccy, level in list(fx_paths.items()):
            drift = rnd.gauss(0.0, 0.012 if ccy in {"USD", "GBP", "CHF"} else 0.008)
            level = max(level * 0.5, min(level * 2.0, level * (1.0 + drift)))
            fx_paths[ccy] = level
            fx[ccy].append({"date": d.isoformat(), "rate": round(level, 6), "source": "synthetic_deterministic_fx"})

    # Asset specifications: key, currency, beta, annual drift/idio vol, asset class, special type.
    specs = {
        "xetra_sap_eur": ("EUR", 1.0, 0.012, "equity", "tech"),
        "nyse_sap_usd": ("USD", 1.0, 0.012, "equity", "tech"),
        "nasdaq_aapl_usd": ("USD", 1.15, 0.018, "equity", "tech"),
        "xetra_vwce_eur": ("EUR", 1.0, 0.000, "fund", "index"),
        "nyse_ustest_usd": ("USD", 0.0, 0.000, "bond", "corp_bond"),
        "xetra_mmf1_eur": ("EUR", 0.0, 0.000, "money_market", "mmf"),
        "otc_priv_chf": ("CHF", 0.35, 0.004, "equity", "private"),
        "lse_ul_gbp": ("GBP", 0.65, 0.010, "equity", "defensive"),
        "crypto_btc_usd": ("USD", 0.9, 0.00, "crypto", "crypto"),
        "nyse_arca_gld_usd": ("USD", 0.1, 0.000, "listed_precious_metal", "gold"),
        "nyse_arca_spy_usd": ("USD", 1.0, 0.000, "fund", "index_us"),
        "manual_xau_physical_eur": ("EUR", 0.05, 0.000, "physical_precious_metal", "gold"),
        "manual_eth_eur": ("EUR", 0.9, 0.00, "crypto", "crypto"),
        "nasdaq_msft_usd": ("USD", 1.05, 0.010, "equity", "tech"),
        "nasdaq_nvda_usd": ("USD", 1.45, 0.030, "equity", "semis"),
        "nyse_xom_usd": ("USD", 0.70, 0.012, "equity", "energy"),
        "nyse_dal_usd": ("USD", 1.25, 0.020, "equity", "airline"),
        "nyse_tsm_adr_usd": ("USD", 1.25, 0.020, "equity", "semis"),
        "nyse_arca_ief_usd": ("USD", 0.0, 0.000, "government_bond", "govt_bond"),
        "nasdaq_lqd_usd": ("USD", 0.15, 0.000, "corporate_bond", "corp_bond"),
        "nyse_arca_sgov_usd": ("USD", 0.0, 0.000, "short_duration", "tbill"),
        "nyse_arca_vnq_usd": ("USD", 0.8, 0.010, "reit", "reit"),
        "xetra_sap_adr_usd": ("USD", 1.0, 0.012, "equity", "tech"),
    }
    prices = {}
    # USTEST corporate bond metadata duration 4.0; IEF 7.5; LQD 8.5; SGOV 0.1.
    duration_map = {"nyse_ustest_usd": 4.0, "nyse_arca_ief_usd": 7.5, "nasdaq_lqd_usd": 8.5, "nyse_arca_sgov_usd": 0.1}
    # Simulate yields/spreads.
    yield_level = 0.060
    spread_level = 0.012
    yield_rows = {}
    spread_rows = {}
    for d in dates:
        regime, _, _ = market_regime(d)
        if regime == "gfc" or regime == "covid":
            yield_level = max(0.005, yield_level - 0.004)
            spread_level = min(0.06, spread_level + 0.004)
        elif regime == "inflation":
            yield_level = min(0.12, yield_level + 0.0045)
            spread_level = min(0.06, spread_level + 0.0015)
        else:
            yield_level = max(0.005, min(0.10, yield_level + rnd.gauss(0.0, 0.0004)))
            spread_level = max(0.005, min(0.05, spread_level + rnd.gauss(0.0, 0.0003)))
        yield_rows[d.isoformat()] = yield_level
        spread_rows[d.isoformat()] = spread_level
    for key, (currency, beta, idio_annual, asset_class, subtype) in specs.items():
        level = 100.0
        rows = []
        prev_yield = None
        prev_spread = None
        for d in dates:
            iso = d.isoformat()
            mret = market_returns[iso]
            if asset_class == "money_market":
                r = ((1.0 + 0.02) ** (1.0 / 12.0) - 1.0) / 12.0 if False else 0.02 / 12.0
            elif asset_class in {"government_bond", "corporate_bond", "short_duration"}:
                y = yield_rows[iso]
                s = spread_rows[iso]
                dy = (y - prev_yield) if prev_yield is not None else 0.0
                ds = (s - prev_spread) if prev_spread is not None else 0.0
                duration = duration_map.get(key, 4.0)
                convexity = 0.5 * duration * duration / 10.0
                r = -duration * dy - 0.5 * convexity * dy * dy - (duration * 0.7 if asset_class in {"corporate_bond", "short_duration"} else 0.0) * ds + y / 12.0
                if regime := market_regime(d)[0] == "gfc" and key == "nyse_ustest_usd":
                    pass
                prev_yield, prev_spread = y, s
            elif subtype == "gold":
                if market_regime(d)[0] in {"gfc", "dotcom"}:
                    r = rnd.gauss(0.010, 0.035) + beta * mret
                elif d.year == 2022:
                    r = rnd.gauss(-0.002, 0.025)
                else:
                    r = rnd.gauss(0.004, 0.035) + beta * mret
            elif asset_class == "crypto":
                if d.year == 2022:
                    r = rnd.gauss(-0.045, 0.11)
                else:
                    r = rnd.gauss(0.015, 0.14) + beta * mret
            elif subtype == "mmf":
                r = 0.0015 + rnd.gauss(0.0, 0.0001)
            elif subtype == "private":
                r = rnd.gauss(0.0045, 0.012) + beta * mret * 0.3
            else:
                regime = market_regime(d)[0]
                adj = 0.0
                if regime == "dotcom" and subtype == "tech":
                    adj = -0.018
                if regime == "gfc":
                    adj = -0.012 if beta > 0.7 else 0.0
                if regime == "covid":
                    adj = -0.03 if asset_class in {"equity", "reit"} else 0.0
                if regime == "inflation":
                    adj = -0.008 if beta > 0.7 else 0.0
                if subtype == "airline" and d in {date(2020, 2, 28), date(2020, 3, 28)}:
                    adj = -0.07
                if subtype == "semis" and d.year == 2022:
                    adj = -0.015
                r = beta * mret + adj + rnd.gauss(idio_annual / 12.0, idio_annual / math.sqrt(12.0) if idio_annual else 0.0005)
            r = max(-0.55, min(0.45, r))
            level *= 1.0 + r
            rows.append({"date": iso, "close": round(level, 4), "currency": currency, "source": "synthetic_deterministic_history", "adjusted": True})
        prices[key] = rows
        # Also expose by uppercase symbol-like key for generic matching.
        prices[key.split("_")[-1].upper()] = rows if len(key.split("_")[-1]) > 2 and key.split("_")[-1].upper() not in prices else prices.get(key.split("_")[-1].upper(), rows)
    # Explicit metadata.
    metadata = {
        "nyse_ustest_usd": {
            "risk_asset_class": "corporate_bond",
            "duration": 4.0,
            "convexity": 10.0,
            "credit_spread": 0.012,
            "maturity": "2030-06-30",
            "coupon": 0.04,
            "issuer_type": "corporate",
            "rating": "BBB",
            "liquidity_days": 5,
            "liquidation_cost_bps": 25,
        },
        "nyse_arca_ief_usd": {
            "risk_asset_class": "government_bond",
            "duration": 7.5,
            "convexity": 70.0,
            "credit_spread": 0.0,
            "maturity": "2034-08-15",
            "coupon": 0.038,
            "issuer_type": "government",
            "rating": "AA",
            "liquidity_days": 1,
            "liquidation_cost_bps": 8,
        },
        "nasdaq_lqd_usd": {
            "risk_asset_class": "corporate_bond",
            "duration": 8.5,
            "convexity": 90.0,
            "credit_spread": 0.012,
            "maturity": "2034-07-15",
            "coupon": 0.043,
            "issuer_type": "corporate",
            "rating": "A",
            "spread_duration": 8.0,
            "liquidity_days": 3,
            "liquidation_cost_bps": 25,
        },
        "nyse_arca_sgov_usd": {
            "risk_asset_class": "short_duration",
            "duration": 0.1,
            "convexity": 0.05,
            "credit_spread": 0.0,
            "maturity": "2027-01-15",
            "coupon": 0.045,
            "issuer_type": "government",
            "liquidity_days": 1,
            "liquidation_cost_bps": 5,
        },
        "xetra_mmf1_eur": {
            "risk_asset_class": "money_market",
            "duration": 0.05,
            "nominal_preservation": True,
            "counterparty": "prime_money_market_funds",
            "liquidity_days": 1,
            "liquidation_cost_bps": 2,
        },
        "manual_xau_physical_eur": {
            "risk_asset_class": "physical_precious_metal",
            "precious_metal_form": "physical",
            "metal": "gold",
            "custody": "allocated_vault",
            "liquidity_days": 30,
            "liquidation_cost_bps": 200,
        },
        "nyse_arca_gld_usd": {
            "risk_asset_class": "listed_precious_metal",
            "precious_metal_form": "financial",
            "metal": "gold",
            "custodian": "trustee",
            "liquidity_days": 1,
            "liquidation_cost_bps": 20,
        },
        "crypto_btc_usd": {"risk_asset_class": "crypto", "continuous_trading": True, "custody": "exchange_custody", "liquidity_days": 1, "liquidation_cost_bps": 100},
        "manual_eth_eur": {
            "risk_asset_class": "crypto",
            "continuous_trading": True,
            "custody": "self_custody",
            "liquidity_days": 1,
            "liquidation_cost_bps": 100,
            "custody_risk": "elevated_self_custody",
        },
        "otc_priv_chf": {"risk_asset_class": "equity", "liquidity_days": 365, "liquidation_cost_bps": 500},
        "nyse_arca_vnq_usd": {"risk_asset_class": "reit", "liquidity_days": 3, "liquidation_cost_bps": 25, "distribution_yield": 0.038},
        "nyse_xom_usd": {"risk_asset_class": "equity", "equity_beta": 0.75, "distribution_yield": 0.035, "equity_scale_m": 430000.0, "shares_m": 4100.0},
        "nyse_dal_usd": {"risk_asset_class": "equity", "equity_beta": 1.2, "distribution_yield": 0.012, "equity_scale_m": 50000.0, "shares_m": 650.0},
        "nyse_tsm_adr_usd": {"risk_asset_class": "equity", "equity_beta": 1.3, "distribution_yield": 0.015, "equity_scale_m": 500000.0, "shares_m": 25900.0},
        "xetra_vwce_eur": {"risk_asset_class": "fund", "liquidity_days": 1, "liquidation_cost_bps": 8},
        "nyse_arca_spy_usd": {"risk_asset_class": "equity_etf", "liquidity_days": 1, "liquidation_cost_bps": 8},
    }
    market_data = {
        "as_of": "2026-12-22",
        "base_currency": "EUR",
        "data_classification": "synthetic_mathematical_demo",
        "source_notes": ["Deterministic generated synthetic market prices and FX for mathematical testing; NOT observed historical market data."],
        "benchmark": {"id": "global_equity_eur", "name": "Synthetic Global Equity Index (EUR)", "currency": "EUR", "frequency": "monthly_return", "series": benchmark_series},
        "risk_free": {"id": "eur_3m_bill", "name": "Synthetic EUR 3m risk-free rate", "currency": "EUR", "frequency": "annual_rate", "series": risk_free},
        "prices": prices,
        "fx": fx,
        "stress_periods": stress_periods,
        "instrument_metadata": metadata,
        "economic_factor_map": {
            "xetra_sap_eur": ["ai_infrastructure_capex", "fx"],
            "nyse_sap_usd": ["ai_infrastructure_capex", "fx"],
            "nasdaq_aapl_usd": ["ai_infrastructure_capex", "consumer_demand"],
            "xetra_vwce_eur": ["consumer_demand"],
            "nasdaq_msft_usd": ["ai_infrastructure_capex"],
            "nasdaq_nvda_usd": ["semiconductor_demand_capacity", "ai_infrastructure_capex"],
            "nyse_xom_usd": ["oil_energy", "inflation"],
            "nyse_dal_usd": ["oil_energy", "consumer_demand"],
            "nyse_tsm_adr_usd": ["semiconductor_demand_capacity", "geopolitical_concentration"],
            "nyse_arca_ief_usd": ["interest_rates", "inflation"],
            "nasdaq_lqd_usd": ["interest_rates", "credit_spreads"],
            "nyse_arca_sgov_usd": ["interest_rates"],
            "xetra_mmf1_eur": ["interest_rates", "inflation"],
            "nyse_arca_gld_usd": ["inflation"],
            "nyse_arca_spy_usd": ["consumer_demand"],
            "lse_ul_gbp": ["consumer_demand", "fx"],
            "nasdaq_aapl_usd": ["ai_infrastructure_capex", "consumer_demand"],
            "xetra_sap_adr_usd": ["ai_infrastructure_capex", "fx"],
            "CRYPTO_BTC_USD": ["dynamic:crypto"],
            "XAU_PHYSICAL": ["inflation"],
            "ETH": ["dynamic:crypto"],
        },
    }
    (OUT / "risk_market_data.json").write_text(json.dumps(market_data, indent=2) + "\n", encoding="utf-8")

    # Realistic diversified portfolio with monthly snapshots (actual historical path) and transactions/flows.
    def lot(lot_id, listing_id, issuer_id, symbol, asset_class, currency, qty, currency_price, date_text):
        return {
            "lot_id": lot_id,
            "account_id": "BROKER_EUR" if currency in {"EUR"} else "BROKER_USD",
            "listing_id": listing_id,
            "instrument_id": listing_id.split("_")[-2] if "_" in listing_id else listing_id,
            "issuer_id": issuer_id,
            "symbol": symbol,
            "currency": currency,
            "quantity": qty,
            "market_price": currency_price,
            "market_value": qty * currency_price,
            "market_value_currency": currency,
            "cost_basis": qty * currency_price * 0.88,
            "cost_currency": currency,
            "acquisition_date": "2024-01-15",
            "locked": False,
            "restricted": False,
            "nontradable": False,
        }

    fixtures = [
        ("lot_vwce", "xetra_vwce_eur", "vanguard", "VWCE", "fund", "EUR", 120.0, 100.0),
        ("lot_aapl", "nasdaq_aapl_usd", "apple", "AAPL", "equity", "USD", 25.0, 210.0),
        ("lot_msft", "nasdaq_msft_usd", "microsoft", "MSFT", "equity", "USD", 12.0, 420.0),
        ("lot_xom", "nyse_xom_usd", "exxon", "XOM", "equity", "USD", 30.0, 150.0),
        ("lot_dal", "nyse_dal_usd", "delta", "DAL", "equity", "USD", 40.0, 75.0),
        ("lot_tsm", "nyse_tsm_adr_usd", "tsmc", "TSM", "equity", "USD", 18.0, 220.0),
        ("lot_ief", "nyse_arca_ief_usd", "us_treasury", "IEF", "government_bond", "USD", 60.0, 95.0),
        ("lot_lqd", "nasdaq_lqd_usd", "investment_grade_credit", "LQD", "corporate_bond", "USD", 40.0, 105.0),
        ("lot_sgov", "nyse_arca_sgov_usd", "us_tbill", "SGOV", "short_duration", "USD", 30.0, 100.0),
        ("lot_mmf", "xetra_mmf1_eur", "money_market_fund", "MMF1", "money_market", "EUR", 40.0, 100.0),
        ("lot_xau", "manual_xau_physical_eur", "physical_gold", "XAU_PHYSICAL", "physical_precious_metal", "EUR", 0.06, 65000.0),
        ("lot_gld", "nyse_arca_gld_usd", "gold_trust", "GLD", "listed_precious_metal", "USD", 15.0, 190.0),
        ("lot_btc", "crypto_btc_usd", "bitcoin", "BTC", "crypto", "USD", 0.04, 62000.0),
        ("lot_eth", "manual_eth_eur", "ethereum", "ETH", "crypto", "EUR", 0.5, 3000.0),
        ("lot_vnq", "nyse_arca_vnq_usd", "vanguard_reit", "VNQ", "reit", "USD", 18.0, 95.0),
        ("lot_priv", "otc_priv_chf", "private_health", "PRIV", "equity", "CHF", 8.0, 100.0),
    ]
    # Build 36 monthly snapshots from 2024-01-31 to 2026-12-31; quantities step up once at 2025-06.
    snapshot_dates = [
        date(2024, 1, 31),
        date(2024, 2, 29),
        date(2024, 3, 31),
        date(2024, 4, 30),
        date(2024, 5, 31),
        date(2024, 6, 30),
        date(2024, 7, 31),
        date(2024, 8, 31),
        date(2024, 9, 30),
        date(2024, 10, 31),
        date(2024, 11, 30),
        date(2024, 12, 31),
        date(2025, 1, 31),
        date(2025, 2, 28),
        date(2025, 3, 31),
        date(2025, 4, 30),
        date(2025, 5, 31),
        date(2025, 6, 30),
        date(2025, 7, 31),
        date(2025, 8, 31),
        date(2025, 9, 30),
        date(2025, 10, 31),
        date(2025, 11, 30),
        date(2025, 12, 31),
        date(2026, 1, 31),
        date(2026, 2, 28),
        date(2026, 3, 31),
        date(2026, 4, 30),
        date(2026, 5, 31),
        date(2026, 6, 30),
        date(2026, 7, 31),
        date(2026, 8, 31),
        date(2026, 9, 30),
        date(2026, 10, 31),
        date(2026, 11, 30),
        date(2026, 12, 22),
    ]
    portfolio = {
        "schema_version": "portfolio-v1",
        "portfolio_id": "diversified-risk-demo",
        "base_currency": "EUR",
        "history_classification": "synthetic_mathematical_demo",
        "portfolio_origin": "generated deterministic synthetic portfolio and synthetic market history for mathematical testing; not observed market performance",
        "accounts": {
            "BROKER_EUR": {"account_id": "BROKER_EUR", "name": "EUR Brokerage", "base_currency": "EUR", "account_type": "brokerage"},
            "BROKER_USD": {"account_id": "BROKER_USD", "name": "USD Brokerage", "base_currency": "USD", "account_type": "brokerage"},
            "EXTERNAL_CRYPTO": {"account_id": "EXTERNAL_CRYPTO", "name": "External custody wallet", "base_currency": "EUR", "account_type": "external_wallet"},
        },
        "issuers": {},
        "instruments": {},
        "listings": {},
        "lots": [],
        "transactions": [],
        "cash_positions": [],
        "pending_orders": [],
        "corporate_actions": [],
        "broker_totals": [],
        "lookthrough_holdings": [],
        "snapshots": [],
        "fx_rates": {},
        "fx_rate_history": [],
        "market_price_history": [],
        "imports": [],
        "import_issues": [],
        "created_at": "2024-01-01T00:00:00Z",
        "updated_at": "2026-12-22T00:00:00Z",
    }
    # Add issuers/listings/instruments.
    for lot_id, listing_id, issuer_id, symbol, asset_class, currency, qty, price in fixtures:
        portfolio["issuers"].setdefault(
            issuer_id,
            {
                "issuer_id": issuer_id,
                "name": issuer_id.replace("_", " ").title(),
                "sector": "Technology"
                if asset_class in {"equity", "fund"} and symbol in {"AAPL", "MSFT", "SAP", "TSM", "VWCE"}
                else ("Energy" if symbol == "XOM" else ("Financial Services" if asset_class in {"government_bond", "corporate_bond", "short_duration", "money_market"} else "Diversified")),
                "country": "United States" if currency == "USD" else ("Taiwan" if symbol == "TSM" else "Global"),
            },
        )
        portfolio["listings"].setdefault(listing_id, {"listing_id": listing_id, "ticker": symbol, "exchange": "SYNTHETIC", "currency": currency, "name": symbol})
        portfolio["instruments"].setdefault(
            listing_id.split("_")[-2] if "_" in listing_id else listing_id,
            {"instrument_id": listing_id.split("_")[-2] if "_" in listing_id else listing_id, "name": symbol, "asset_class": asset_class, "currency": currency, "isin": None},
        )
    # Snapshots monthly: active lots with slight quantity changes and cash.
    for idx, sdate in enumerate(snapshot_dates):
        lots = []
        for lot_id, listing_id, issuer_id, symbol, asset_class, currency, qty, price in fixtures:
            adj_qty = qty
            if idx >= 18 and lot_id in {"lot_aapl", "lot_msft", "lot_tsm"}:
                adj_qty = qty * 1.08
            if idx >= 24 and lot_id == "lot_xom":
                adj_qty = qty * 0.90
            row = lot(lot_id, listing_id, issuer_id, symbol, asset_class, currency, round(adj_qty, 6), price, sdate.isoformat())
            row["account_id"] = "EXTERNAL_CRYPTO" if lot_id == "lot_eth" else row["account_id"]
            if lot_id == "lot_priv":
                row["locked"] = True
                row["restricted"] = True
                row["nontradable"] = True
            row["_snapshot_statement_date"] = sdate.isoformat()
            lots.append(row)
        cash = [
            {"account_id": "BROKER_EUR", "currency": "EUR", "settled_amount": 8000.0 + idx * 25.0, "unsettled_amount": 0.0, "reserved_amount": 0.0, "locked_amount": 0.0},
            {"account_id": "BROKER_USD", "currency": "USD", "settled_amount": 2500.0, "unsettled_amount": 0.0, "reserved_amount": 0.0, "locked_amount": 0.0},
            {"account_id": "EXTERNAL_CRYPTO", "currency": "EUR", "settled_amount": 1000.0, "unsettled_amount": 0.0, "reserved_amount": 0.0, "locked_amount": 0.0},
        ]
        portfolio["snapshots"].append(
            {
                "snapshot_id": f"snap_{sdate.isoformat()}",
                "import_id": f"imp_{sdate.isoformat()}",
                "account_id": "ALL",
                "account_ids": ["BROKER_EUR", "BROKER_USD", "EXTERNAL_CRYPTO"],
                "statement_date": sdate.isoformat(),
                "imported_at": f"{sdate.isoformat()}T23:00:00Z",
                "import_mode": "snapshot",
                "lots": lots,
                "cash_positions": cash,
                "pending_orders": [],
                "broker_totals": [],
                "statement_date_source": "synthetic_monthly_snapshot",
            }
        )
    # Active latest state.
    latest = portfolio["snapshots"][-1]
    portfolio["lots"] = latest["lots"]
    portfolio["cash_positions"] = latest["cash_positions"]
    # Transactions: contributions/withdrawals, dividends, fees, buys/sells for performance decomposition.
    portfolio["transactions"] = [
        {"transaction_id": "tx_dep_2024", "type": "deposit", "trade_date": "2024-01-10", "amount": 25000.0, "currency": "EUR", "account_id": "BROKER_EUR"},
        {"transaction_id": "tx_dep_2025", "type": "deposit", "trade_date": "2025-06-10", "amount": 5000.0, "currency": "EUR", "account_id": "BROKER_EUR"},
        {"transaction_id": "tx_wd_2026", "type": "withdrawal", "trade_date": "2026-03-15", "amount": -2000.0, "currency": "EUR", "account_id": "BROKER_EUR"},
        {"transaction_id": "tx_div_xom_2024", "type": "dividend", "trade_date": "2024-06-12", "amount": 120.0, "currency": "USD", "symbol": "XOM"},
        {"transaction_id": "tx_div_lqd_2024", "type": "dividend", "trade_date": "2024-09-12", "amount": 85.0, "currency": "USD", "symbol": "LQD"},
        {"transaction_id": "tx_div_xom_2025", "type": "dividend", "trade_date": "2025-06-12", "amount": 150.0, "currency": "USD", "symbol": "XOM"},
        {"transaction_id": "tx_div_vnq_2025", "type": "dividend", "trade_date": "2025-09-12", "amount": 95.0, "currency": "USD", "symbol": "VNQ"},
        {"transaction_id": "tx_div_xom_2026", "type": "dividend", "trade_date": "2026-06-12", "amount": 110.0, "currency": "USD", "symbol": "XOM"},
        {"transaction_id": "tx_fee_2024", "type": "fee", "trade_date": "2024-12-31", "amount": -25.0, "currency": "EUR"},
        {"transaction_id": "tx_fee_2025", "type": "fee", "trade_date": "2025-12-31", "amount": -30.0, "currency": "EUR"},
        {"transaction_id": "tx_fee_2026", "type": "fee", "trade_date": "2026-12-15", "amount": -28.0, "currency": "EUR"},
        {"transaction_id": "tx_financing_2025", "type": "financing", "trade_date": "2025-09-30", "amount": -12.0, "currency": "EUR"},
        {"transaction_id": "tx_sell_2026", "type": "sell", "trade_date": "2026-06-15", "amount": 450.0, "currency": "USD", "symbol": "XOM", "realized_pnl": 75.0},
    ]
    # ETF lookthrough for VWCE: allocate full 12000 value to underlyings with different factors.
    portfolio["lookthrough_holdings"] = [
        {
            "lookthrough_id": "lt_1",
            "account_id": "BROKER_EUR",
            "fund_instrument_id": "vwce",
            "fund_listing_id": "xetra_vwce_eur",
            "underlying_instrument_id": "aapl",
            "underlying_listing_id": "nasdaq_aapl_usd",
            "issuer_id": "apple",
            "sector": "Technology",
            "country": "United States",
            "currency": "EUR",
            "exposure_value": 4800.0,
            "weight": 0.4,
            "counted_in_nav": False,
        },
        {
            "lookthrough_id": "lt_2",
            "account_id": "BROKER_EUR",
            "fund_instrument_id": "vwce",
            "fund_listing_id": "xetra_vwce_eur",
            "underlying_instrument_id": "msft",
            "underlying_listing_id": "nasdaq_msft_usd",
            "issuer_id": "microsoft",
            "sector": "Technology",
            "country": "United States",
            "currency": "EUR",
            "exposure_value": 3600.0,
            "weight": 0.3,
            "counted_in_nav": False,
        },
        {
            "lookthrough_id": "lt_3",
            "account_id": "BROKER_EUR",
            "fund_instrument_id": "vwce",
            "fund_listing_id": "xetra_vwce_eur",
            "underlying_instrument_id": "xom",
            "underlying_listing_id": "nyse_xom_usd",
            "issuer_id": "exxon",
            "sector": "Energy",
            "country": "United States",
            "currency": "EUR",
            "exposure_value": 2400.0,
            "weight": 0.2,
            "counted_in_nav": False,
        },
        {
            "lookthrough_id": "lt_4",
            "account_id": "BROKER_EUR",
            "fund_instrument_id": "vwce",
            "fund_listing_id": "xetra_vwce_eur",
            "underlying_instrument_id": "sap",
            "underlying_listing_id": "xetra_sap_eur",
            "issuer_id": "sap",
            "sector": "Technology",
            "country": "Germany",
            "currency": "EUR",
            "exposure_value": 1200.0,
            "weight": 0.1,
            "counted_in_nav": False,
        },
    ]
    # Merge FX history into portfolio for point-in-time reconstruction.
    fx_history = []
    for ccy, rows in fx.items():
        for row in rows:
            fx_history.append({"currency": ccy, "rate": row["rate"], "as_of": row["date"], "source": row["source"]})
    portfolio["fx_rate_history"] = fx_history
    (OUT / "diversified_portfolio.json").write_text(json.dumps(portfolio, indent=2) + "\n", encoding="utf-8")
    print("generated", OUT / "risk_market_data.json", OUT / "diversified_portfolio.json")


if __name__ == "__main__":
    main()
