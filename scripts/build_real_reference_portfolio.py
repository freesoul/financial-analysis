# ruff: noqa: E501
"""Build a reconstructed diversified reference portfolio using real historical market data."""

from __future__ import annotations

import bisect
import json
from collections import OrderedDict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "fixtures" / "real" / "portfolio" / "real_market_data.json"
OUT = ROOT / "fixtures" / "real" / "portfolio" / "real_reference_portfolio.json"

TARGETS = OrderedDict(
    [
        ("spy", 0.20),
        ("sap", 0.05),
        ("asml", 0.05),
        ("tsm", 0.05),
        ("xom", 0.05),
        ("dal", 0.03),
        ("aapl", 0.05),
        ("ief", 0.12),
        ("lqd", 0.08),
        ("bil", 0.07),
        ("gld", 0.08),
        ("btc", 0.02),
        ("CASH_EUR", 0.10),
        ("CASH_USD", 0.05),
    ]
)
INITIAL_CAPITAL = 100000.0


def main():
    data = json.loads(DATA.read_text(encoding="utf-8"))
    prices = data["prices"]
    meta = data["instrument_metadata"]
    fx_rows = data["fx"]["USD"]
    fx_dates = [row["date"] for row in fx_rows]
    fx_rates = [row["rate"] for row in fx_rows]

    def fx_on(d):
        idx = bisect.bisect_right(fx_dates, d) - 1
        return fx_rates[idx] if idx >= 0 else None

    def price_on(asset, d):
        rows = prices[asset]
        dates = [row["date"] for row in rows]
        idx = bisect.bisect_right(dates, d) - 1
        return rows[idx]["close"] if idx >= 0 else None

    start = date(2016, 1, 29)
    end = date(2026, 11, 30)
    snapshot_dates = []
    for row in data["benchmark"]["series"]:
        d = date.fromisoformat(row["date"][:10])
        if start <= d <= end:
            snapshot_dates.append(d)
    if snapshot_dates[0] > start:
        snapshot_dates.insert(0, start)
    if snapshot_dates[-1] < end:
        snapshot_dates.append(end)
    # Deduplicate sorted dates.
    snapshot_dates = sorted(set(snapshot_dates))
    start_date = snapshot_dates[0]
    start_iso = start_date.isoformat()
    # Initial quantities from target weights at first date.
    eur_usd_start = fx_on(start_iso)
    quantities = {}
    listings = {}
    instruments = {}
    issuers = {}
    initial_cash_eur = TARGETS["CASH_EUR"] * INITIAL_CAPITAL
    initial_cash_usd = (TARGETS["CASH_USD"] * INITIAL_CAPITAL) / eur_usd_start
    for asset, weight in TARGETS.items():
        if asset.startswith("CASH_"):
            continue
        currency = meta[asset]["currency"]
        price_local = price_on(asset, start_iso)
        fx_rate = 1.0 if currency == "EUR" else fx_on(start_iso)
        base_price = price_local * fx_rate
        qty = weight * INITIAL_CAPITAL / base_price
        quantities[asset] = qty
        listing_id = asset
        listing = {"listing_id": listing_id, "ticker": meta[asset]["symbol"], "exchange": "PUBLIC_MARKET_PROXY", "currency": currency, "name": meta[asset]["symbol"]}
        listings[listing_id] = listing
        instrument_id = f"real_{asset}"
        instruments[instrument_id] = {"instrument_id": instrument_id, "asset_class": meta[asset]["asset_class"], "currency": currency, "name": meta[asset]["symbol"], "isin": None}
        issuer_id = asset
        issuers[issuer_id] = {
            "issuer_id": issuer_id,
            "name": meta[asset]["symbol"],
            "sector": "Energy" if asset == "xom" else ("Industrials" if asset == "dal" else ("Technology" if asset in {"aapl", "sap", "asml", "tsm"} else "Diversified")),
            "country": "United States" if currency == "USD" else ("Germany" if asset == "sap" else ("Netherlands" if asset == "asml" else "Global")),
        }
    # External flows/fees affect EUR cash after their dates.
    cash_events = [
        {"transaction_id": "real_initial_deposit", "type": "deposit", "trade_date": start_iso, "amount": INITIAL_CAPITAL, "currency": "EUR", "account_id": "BROKER_EUR"},
        {"transaction_id": "real_withdrawal_2021", "type": "withdrawal", "trade_date": "2021-06-15", "amount": -10000.0, "currency": "EUR", "account_id": "BROKER_EUR"},
        {"transaction_id": "real_contribution_2023", "type": "contribution", "trade_date": "2023-06-15", "amount": 5000.0, "currency": "EUR", "account_id": "BROKER_EUR"},
        {"transaction_id": "real_fee_2017", "type": "fee", "trade_date": "2017-12-29", "amount": -60.0, "currency": "EUR"},
        {"transaction_id": "real_fee_2018", "type": "fee", "trade_date": "2018-12-31", "amount": -60.0, "currency": "EUR"},
        {"transaction_id": "real_fee_2019", "type": "fee", "trade_date": "2019-12-31", "amount": -60.0, "currency": "EUR"},
        {"transaction_id": "real_fee_2020", "type": "fee", "trade_date": "2020-12-31", "amount": -60.0, "currency": "EUR"},
        {"transaction_id": "real_fee_2021", "type": "fee", "trade_date": "2021-12-31", "amount": -60.0, "currency": "EUR"},
        {"transaction_id": "real_fee_2022", "type": "fee", "trade_date": "2022-12-30", "amount": -60.0, "currency": "EUR"},
        {"transaction_id": "real_fee_2023", "type": "fee", "trade_date": "2023-12-29", "amount": -60.0, "currency": "EUR"},
        {"transaction_id": "real_fee_2024", "type": "fee", "trade_date": "2024-12-31", "amount": -60.0, "currency": "EUR"},
        {"transaction_id": "real_fee_2025", "type": "fee", "trade_date": "2025-12-31", "amount": -60.0, "currency": "EUR"},
    ]

    def cash_eur_at(d_iso):
        balance = initial_cash_eur
        for ev in cash_events:
            if ev.get("transaction_id") == "real_initial_deposit":
                continue
            if ev["trade_date"] <= d_iso and ev["type"] in {"deposit", "contribution", "fee"}:
                balance += abs(ev["amount"]) if ev["type"] in {"deposit", "contribution"} else -abs(ev["amount"])
            elif ev["trade_date"] <= d_iso and ev["type"] == "withdrawal":
                balance -= abs(ev["amount"])
        return balance

    snapshots = []
    for d in snapshot_dates:
        d_iso = d.isoformat()
        lots = []
        for asset, qty in quantities.items():
            currency = meta[asset]["currency"]
            price_local = price_on(asset, d_iso)
            fx_rate = 1.0 if currency == "EUR" else fx_on(d_iso)
            base_price = price_local * fx_rate
            lots.append(
                {
                    "lot_id": f"real_lot_{asset}",
                    "account_id": "EXTERNAL_CRYPTO" if asset == "btc" else ("BROKER_EUR" if currency == "EUR" else "BROKER_USD"),
                    "listing_id": asset,
                    "instrument_id": f"real_{asset}",
                    "issuer_id": asset,
                    "symbol": meta[asset]["symbol"],
                    "currency": currency,
                    "quantity": qty,
                    "market_price": price_local,
                    "market_value": qty * price_local,
                    "market_value_currency": currency,
                    "cost_basis": qty * price_local,
                    "cost_currency": currency,
                    "acquisition_date": start_iso,
                    "locked": False,
                    "restricted": False,
                    "nontradable": False,
                    "external_asset": asset == "btc",
                    "_snapshot_statement_date": d_iso,
                }
            )
        cash_positions = [
            {"account_id": "BROKER_EUR", "currency": "EUR", "settled_amount": cash_eur_at(d_iso), "unsettled_amount": 0.0, "reserved_amount": 0.0, "locked_amount": 0.0},
            {"account_id": "BROKER_USD", "currency": "USD", "settled_amount": initial_cash_usd, "unsettled_amount": 0.0, "reserved_amount": 0.0, "locked_amount": 0.0},
        ]
        nav = sum(item["market_value"] * (1.0 if item["currency"] == "EUR" else fx_on(d_iso)) for item in lots) + cash_eur_at(d_iso) + initial_cash_usd * fx_on(d_iso)
        snapshots.append(
            {
                "snapshot_id": f"real_snap_{d_iso}",
                "import_id": f"real_import_{d_iso}",
                "account_id": "ALL",
                "account_ids": ["BROKER_EUR", "BROKER_USD", "EXTERNAL_CRYPTO"],
                "statement_date": d_iso,
                "imported_at": f"{d_iso}T23:59:00Z",
                "import_mode": "snapshot",
                "lots": lots,
                "cash_positions": cash_positions,
                "pending_orders": [],
                "broker_totals": [],
                "statement_date_source": "reconstructed_reference_portfolio_real_month_end_prices",
                "reconstructed_nav_base_eur": round(nav, 6),
            }
        )
    latest = snapshots[-1]
    portfolio = {
        "schema_version": "portfolio-v1",
        "portfolio_id": "real-market-diversified-reference-2016-2026",
        "base_currency": "EUR",
        "history_classification": "reconstructed_reference_portfolio_real_market_data",
        "portfolio_origin": "Reconstructed synthetic reference portfolio invested at target weights using real observed daily market data (Yahoo public adjusted closes); not actual investor statement history.",
        "construction_assumptions": [
            "Initial capital EUR 100,000 allocated at target weights on 2016-01-29 using real market prices and EUR/USD FX; buy-and-hold quantities with monthly month-end snapshots.",
            "External flows: EUR 10,000 withdrawal on 2021-06-15 and EUR 5,000 contribution on 2023-06-15; annual EUR 60 fees; not an actual investor account.",
            "Adjusted-close total-return series are used; distributions are embedded in adjusted price returns and not added again as cash dividends.",
            "Proxies: TSM ADR for Asian semiconductor; SPY broad equity ETF; IEF/LQD/BIL US bond/short-duration ETFs; GLD listed gold trust (not physical gold); BTC-USD continuous crypto. No real physical gold or European government bond ETF included.",
        ],
        "accounts": {
            "BROKER_EUR": {"account_id": "BROKER_EUR", "name": "EUR Brokerage (reconstructed)", "base_currency": "EUR", "account_type": "brokerage"},
            "BROKER_USD": {"account_id": "BROKER_USD", "name": "USD Brokerage (reconstructed)", "base_currency": "USD", "account_type": "brokerage"},
            "EXTERNAL_CRYPTO": {"account_id": "EXTERNAL_CRYPTO", "name": "External crypto custody proxy", "base_currency": "EUR", "account_type": "external_wallet"},
        },
        "issuers": issuers,
        "instruments": instruments,
        "listings": listings,
        "lots": latest["lots"],
        "transactions": cash_events,
        "cash_positions": latest["cash_positions"],
        "pending_orders": [],
        "corporate_actions": [],
        "broker_totals": [],
        "lookthrough_holdings": [],
        "snapshots": snapshots,
        "fx_rates": {},
        "fx_rate_history": [{"currency": "USD", "rate": row["rate"], "as_of": row["date"], "source": row["source"]} for row in fx_rows],
        "market_price_history": [],
        "imports": [],
        "import_issues": [],
        "created_at": "2026-12-22T00:00:00Z",
        "updated_at": "2026-12-22T00:00:00Z",
    }
    portfolio["fx_rates"] = {"USD": {"rate": fx_rows[-1]["rate"], "as_of": fx_rows[-1]["date"], "source": fx_rows[-1]["source"]}}
    OUT.write_text(json.dumps(portfolio, indent=2) + "\n", encoding="utf-8")
    print("wrote", OUT, "snapshots", len(snapshots), "latest nav", snapshots[-1]["reconstructed_nav_base_eur"])


if __name__ == "__main__":
    main()
