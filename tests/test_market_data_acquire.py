"""Offline tests for automatic market-data acquisition (synthetic Yahoo payloads)."""

import json
import unittest
from datetime import date

from invest.brokers.market_data_acquire import build_market_data, fx_pairs, parse_chart, yahoo_symbol


def chart_payload(dates, closes, currency="EUR"):
    return json.dumps(
        {
            "chart": {
                "result": [
                    {
                        "meta": {"currency": currency},
                        "timestamp": [d for d in range(len(dates))],
                        "indicators": {"adjclose": [{"adjclose": closes}], "quote": [{"close": closes}]},
                    }
                ]
            }
        }
    ).encode()


class MarketDataAcquireTests(unittest.TestCase):
    def test_yahoo_symbol_suffix_by_exchange(self):
        self.assertEqual(yahoo_symbol("BNP", "EUR", "SBF"), "BNP.PA")
        self.assertEqual(yahoo_symbol("MSF", "EUR", "IBIS"), "MSF.DE")
        self.assertEqual(yahoo_symbol("ASML", "EUR", "AEB"), "ASML.AS")
        self.assertEqual(yahoo_symbol("BTC CRYPTO", "USD", "ZEROHASHE"), "BTC-USD")
        self.assertEqual(yahoo_symbol("AAPL", "USD", "NASDAQ"), "AAPL")

    def test_parse_chart(self):
        payload = chart_payload([0, 1, 2], [100.0, None, 101.0])
        parsed = parse_chart(payload)
        # timestamp 0/1/2 -> dates; None skipped
        self.assertEqual(len(parsed["adj_close"]), 2)

    def test_fx_pairs(self):
        portfolio = {"base_currency": "EUR", "lots": [{"currency": "USD"}, {"currency": "EUR"}], "cash_positions": [{"currency": "DKK"}]}
        self.assertEqual(fx_pairs(portfolio), ["DKK", "USD"])

    def test_build_market_data_resolves_instrument_symbols(self):
        portfolio = {
            "base_currency": "EUR",
            "lots": [
                {"instrument_id": "i1", "listing_id": "l1", "currency": "EUR", "market_value_currency": "EUR"},
                {"instrument_id": "i2", "listing_id": "l2", "currency": "USD", "market_value_currency": "USD"},
            ],
            "instruments": {"i1": {"symbol": "BNP"}, "i2": {"symbol": "AAPL"}},
            "listings": {"l1": {"exchange": "SBF", "ticker": "BNP"}, "l2": {"exchange": "NASDAQ", "ticker": "AAPL"}},
            "cash_positions": [{"currency": "USD"}],
        }

        def http_get(url):
            # Return a small valid series in the currency Yahoo reports for that symbol.
            currency = "EUR" if ("BNP" in url or "EURUSD" in url) else "USD"
            return chart_payload([0, 1, 2], [10.0, 11.0, 12.0], currency=currency)

        market = build_market_data(portfolio, http_get, as_of=date(2026, 12, 23))
        self.assertIn("BNP", market["prices"])
        self.assertIn("AAPL", market["prices"])
        self.assertEqual(market["coverage"]["fetched"], 2)
        self.assertIn("USD", market.get("fx", {}))
        # FX stored base-per-unit (inverted)
        self.assertAlmostEqual(market["fx"]["USD"][0]["rate"], 1 / 12.0)  # last observation


if __name__ == "__main__":
    unittest.main()
