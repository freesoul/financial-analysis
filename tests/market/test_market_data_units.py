"""Offline regression tests for currency-correct market-data acquisition (7.1.3B).

These tests lock down the fixes for the specific defects that produced wrong
portfolio performance and risk figures:

* an FX series used with the wrong direction (1/rate) overstated NAV by ~EUR 6.7k;
* eToro qualified/bogus symbols (``MU.RTH``, ``AVGO.EUR``) leaking a US series
  into a EUR holding;
* UK pence (``GBp``) quotes mixed with pounds;
* a single short-history instrument collapsing the whole covariance sample.
"""

import json
import unittest
from datetime import date
from urllib.parse import unquote

from invest.brokers.market_data_acquire import (
    build_market_data,
    detect_price_scale,
    fetch_series,
    normalise_symbol,
    yahoo_symbol,
)

PORTFOLIO_AS_OF = date(2026, 12, 23)


def chart_payload(days, closes, currency="EUR", *, not_found=False):
    if not_found:
        return json.dumps({"chart": {"result": None, "error": {"code": "Not Found", "description": "delisted"}}}).encode()
    return json.dumps(
        {
            "chart": {
                "result": [
                    {
                        "meta": {"currency": currency},
                        "timestamp": list(range(len(days))),
                        "indicators": {"adjclose": [{"adjclose": closes}], "quote": [{"close": closes}]},
                    }
                ]
            }
        }
    ).encode()


def _lot(instrument_id, listing_id, *, currency, quantity=1.0, value=None):
    return {
        "instrument_id": instrument_id,
        "listing_id": listing_id,
        "quantity": quantity,
        "currency": currency,
        "market_value_currency": currency,
        "market_value": value if value is not None else quantity,
    }


def fake_provider(series):
    """Return an ``http_get`` that serves the given ``{symbol: payload}`` map."""

    def http_get(url):
        for symbol, payload in series.items():
            if f"/{symbol}?" in unquote(url):
                return payload
        return chart_payload([0], [1.0], "USD", not_found=True)

    return http_get


class MarketDataUnitsTests(unittest.TestCase):
    def test_normalise_symbol_strips_bogus_and_splits_suffix(self):
        self.assertEqual(normalise_symbol("MU.RTH"), ("MU", None))
        self.assertEqual(normalise_symbol("AVGO.EUR"), ("AVGO", "EUR"))
        self.assertEqual(normalise_symbol("RR.L"), ("RR", "L"))
        self.assertEqual(normalise_symbol("KO"), ("KO", None))

    def test_yahoo_symbol_rth_suffix_removed(self):
        self.assertEqual(yahoo_symbol("MU.RTH", "USD", None), "MU")
        self.assertEqual(yahoo_symbol("SNDK.RTH", "USD", None), "SNDK")

    def test_detect_price_scale(self):
        provider = [100.0, 101.0, 102.0, 103.0, 104.0]
        self.assertEqual(detect_price_scale(provider, [100.0, 100.5, 101.0, 102.0, 103.0])["convention"], "major_units")
        self.assertEqual(detect_price_scale([p * 100 for p in provider], [100.0, 100.5, 101.0, 102.0, 103.0])["convention"], "minor_units_pence")
        # Too few observations cannot justify rescaling.
        self.assertEqual(detect_price_scale(provider[:3], provider[:3])["convention"], "unknown")

    def test_currency_mismatch_not_relabelled(self):
        portfolio = {
            "base_currency": "EUR",
            "lots": [_lot("i1", "l1", currency="EUR")],
            "instruments": {"i1": {"symbol": "XYZ"}},
            "listings": {"l1": {"exchange": "IBIS", "ticker": "XYZ"}},
            "cash_positions": [],
        }
        # Provider returns a USD series for an EUR holding -> must be missing, not relabelled.
        market = build_market_data(portfolio, fake_provider({"XYZ.DE": chart_payload([0, 1], [10.0, 11.0], "USD")}), as_of=PORTFOLIO_AS_OF, include_fx=False)
        self.assertNotIn("i1", market["prices"])
        attempt = market["coverage"]["missing"][0]["attempts"][0]
        self.assertEqual(attempt["rejected"], "currency_mismatch:USD")
        # Never relabelled to EUR; the series is not silently accepted.
        self.assertEqual(market["coverage"]["fetched"], 0)

    def test_etoro_bogus_suffix_resolves_domestic_series(self):
        portfolio = {
            "base_currency": "EUR",
            "lots": [_lot("e1", None, currency="USD", value=500.0)],
            "instruments": {"e1": {"symbol": "MU.RTH"}},
            "listings": {},
            "cash_positions": [],
        }
        market = build_market_data(portfolio, fake_provider({"MU": chart_payload([0, 1, 2], [100.0, 101.0, 102.0], "USD")}), as_of=PORTFOLIO_AS_OF, include_fx=False)
        self.assertIn("e1", market["prices"])
        self.assertEqual(market["instrument_metadata"]["e1"]["currency"], "USD")
        self.assertEqual(market["coverage"]["fetched"], 1)

    def test_pence_series_normalised_to_pounds(self):
        portfolio = {
            "base_currency": "EUR",
            "lots": [_lot("g1", None, currency="EUR")],
            "instruments": {"g1": {"symbol": "RR.L", "name": "Rolls-Royce"}},
            "listings": {},
            "cash_positions": [{"currency": "GBP"}],
        }
        # Yahoo reports UK pence quotes with the exact marker "GBp" (minor units);
        # EURGBP=X gives GBP per EUR (0.5 here -> 1 GBP = 2 EUR), the inverse of base-per-unit.
        series = {"RR.L": chart_payload([0, 1], [1000.0, 1010.0], "GBp"), "EURGBP=X": chart_payload([0, 1], [0.5, 0.5], "GBP")}
        market = build_market_data(portfolio, fake_provider(series), as_of=PORTFOLIO_AS_OF)
        meta = market["instrument_metadata"]["g1"]
        self.assertEqual(meta["unit_convention"], "major_units_after_pence_conversion")
        last = market["prices"]["g1"][-1]["close"]
        # 1010 pence -> 10.10 GBP -> * 2.0 EUR per GBP = 20.20 EUR; pence never treated as major units.
        self.assertAlmostEqual(last, 20.2, places=4)

    def test_short_history_does_not_truncate_other_series(self):
        portfolio = {
            "base_currency": "EUR",
            "lots": [_lot("a", "l1", currency="EUR"), _lot("b", "l2", currency="EUR")],
            "instruments": {"a": {"symbol": "LONG"}, "b": {"symbol": "NEW"}},
            "listings": {"l1": {"exchange": "IBIS"}, "l2": {"exchange": "IBIS"}},
            "cash_positions": [],
        }
        long_payload = chart_payload(list(range(500)), [100.0 + i for i in range(500)], "EUR")
        short_payload = chart_payload(list(range(30)), [50.0 + i for i in range(30)], "EUR")
        market = build_market_data(portfolio, fake_provider({"LONG.DE": long_payload, "NEW.DE": short_payload}), as_of=PORTFOLIO_AS_OF, include_fx=False)
        self.assertEqual(len(market["prices"]["l1"]), 500)
        self.assertEqual(len(market["prices"]["l2"]), 30)

    def test_bare_symbol_collision_not_written(self):
        portfolio = {
            "base_currency": "EUR",
            "lots": [_lot("x1", None, currency="USD"), _lot("x2", None, currency="USD")],
            "instruments": {"x1": {"symbol": "MU.RTH"}, "x2": {"symbol": "MU"}},
            "listings": {},
            "cash_positions": [],
        }
        market = build_market_data(portfolio, fake_provider({"MU": chart_payload([0, 1], [1.0, 2.0], "USD")}), as_of=PORTFOLIO_AS_OF, include_fx=False)
        self.assertIn("x1", market["prices"])
        self.assertIn("x2", market["prices"])
        collisions = market["coverage"]["symbol_collisions"]
        self.assertTrue(any(row["symbol"] == "MU" for row in collisions))

    def test_fx_direction_and_cross_check(self):
        portfolio = {"base_currency": "EUR", "lots": [_lot("u", "l1", currency="USD")], "instruments": {"u": {"symbol": "AAPL"}}, "listings": {"l1": {"exchange": "NASDAQ"}}, "cash_positions": []}
        market = build_market_data(
            portfolio,
            fake_provider({"AAPL": chart_payload([0, 1], [10.0, 11.0], "USD"), "EURUSD=X": chart_payload([0, 1], [1.25, 1.25], "USD")}),
            as_of=PORTFOLIO_AS_OF,
        )
        # EURUSD=X = USD per EUR = 1.25 -> EUR per USD = 0.8 (base per unit).
        self.assertAlmostEqual(market["fx"]["USD"][-1]["rate"], 0.8, places=6)
        evidence = (market.get("fx_evidence") or {}).get("USD") or {}
        # Without a configured second source there is no cross-check evidence; the stored
        # level must still be base-per-unit (EUR per USD).
        self.assertEqual(evidence.get("primary_source", "yahoo_fx"), "yahoo_fx")

    def test_nav_weights_and_unresolved(self):
        portfolio = {
            "base_currency": "EUR",
            "lots": [_lot("ok", "l1", currency="EUR", value=100.0), _lot("miss", "l2", currency="EUR", value=25.0)],
            "instruments": {"ok": {"symbol": "AAA"}, "miss": {"symbol": "ZZZ"}},
            "listings": {"l1": {"exchange": "IBIS"}, "l2": {"exchange": "IBIS"}},
            "cash_positions": [],
        }
        market = build_market_data(portfolio, fake_provider({"AAA.DE": chart_payload([0, 1], [1.0, 2.0], "EUR")}), as_of=PORTFOLIO_AS_OF, include_fx=False)
        self.assertAlmostEqual(market["coverage"]["fetched_nav_weight"], 100.0)
        self.assertAlmostEqual(market["coverage"]["unresolved_nav_weight"], 25.0)


class _FakeEodhd:
    def __init__(self, series):
        self.series = series

    def eod(self, symbol, from_date, to_date, limit_rows=100000):
        rows = self.series.get(symbol)
        if not rows:
            raise RuntimeError("no rows")
        return {"rows": [{"date": d, "close": c, "adjusted_close": c} for d, c in rows], "source_url": "https://eodhd.example"}

    def fx_series(self, pair, from_date, to_date):
        return {"rows": [], "currency_base": pair[:3], "currency_quote": pair[3:]}


class MarketDataFallbackTests(unittest.TestCase):
    def test_eodhd_fallback_when_yahoo_missing(self):
        portfolio = {
            "base_currency": "EUR",
            "lots": [_lot("f1", None, currency="EUR")],
            "instruments": {"f1": {"symbol": "WGLD", "name": "WisdomTree Core Physical Gold ETC"}},
            "listings": {},
            "cash_positions": [],
        }
        eodhd = _FakeEodhd({"WGLD.XETRA": [("2026-12-22", 356.88), ("2026-12-23", 357.0)]})
        # Yahoo misses (currency-tagged / unfetchable), EODHD resolves the domestic venue.
        market = build_market_data(portfolio, fake_provider({}), as_of=PORTFOLIO_AS_OF, include_fx=False, eodhd=eodhd)
        self.assertEqual(market["instrument_metadata"]["f1"]["provider"], "eodhd")
        self.assertEqual(market["instrument_metadata"]["f1"]["inferred"]["fund_like"], True)

    def test_query2_fallback_on_not_found_body(self):
        # The fallback is exercised at the fetch layer: query1 "Not Found" -> query2 succeeds.
        calls = []

        def http_get(url):
            calls.append(url)
            if "query1" in url:
                return chart_payload([], [], "EUR", not_found=True)
            return chart_payload([0, 1], [1.0, 2.0], "EUR")

        series = fetch_series(http_get, "AAA.DE")
        self.assertEqual(series["status"], "ok")
        self.assertTrue(any("query2" in url for url in calls))
        self.assertEqual([attempt["status"] for attempt in series["attempts"]], ["not_found", "ok"])


if __name__ == "__main__":
    unittest.main()


class RobustnessTests(unittest.TestCase):
    def test_parse_chart_skips_non_numeric_closes(self):
        from invest.brokers.market_data_acquire import parse_chart

        payload = json.dumps(
            {
                "chart": {
                    "result": [
                        {
                            "meta": {"currency": "EUR"},
                            "timestamp": [1, 2, 3],
                            "indicators": {"adjclose": [{"adjclose": ["bad", 10.0, None]}], "quote": [{"close": [5.0, 11.0, 12.0]}]},
                        }
                    ]
                }
            }
        ).encode()
        parsed = parse_chart(payload)
        self.assertEqual(parsed["status"], "ok")
        self.assertEqual(len(parsed["dates"]), 1)  # only the valid numeric point survives
        self.assertEqual(parsed["adj_close"], [10.0])

    def test_yahoo_venue_alternates_for_gettex_eur(self):
        from invest.brokers.market_data_acquire import yahoo_venue_alternates

        alts = yahoo_venue_alternates("OM3G", "EUR", "GETTEX2")
        self.assertIn("OM3G.MU", alts)
        # No alternates for non-EUR or already-qualified symbols.
        self.assertEqual(yahoo_venue_alternates("OM3G", "USD", "NASDAQ"), [])
        self.assertEqual(yahoo_venue_alternates("RR.L", "EUR", "GETTEX2"), [])


class AlternateIdentityTests(unittest.TestCase):
    def test_om3g_alternate_passes_without_contradiction(self):
        from invest.brokers.market_data_acquire import verify_alternate_identity

        result = verify_alternate_identity("OM3G", {"currency": "EUR", "long_name": "iShares IV Public Limited Company - iShares $ Ultrashort Bond UCITS ETF"}, "EUR")
        self.assertTrue(result["verified"])

    def test_share_class_income_mismatch_rejected(self):
        from invest.brokers.market_data_acquire import verify_alternate_identity

        result = verify_alternate_identity("iShares $ Ultrashort Bond UCITS ETF USD (Acc)", {"currency": "EUR", "long_name": "iShares USD Ultrashort Bond UCITS ETF (Dist)"}, "EUR")
        self.assertFalse(result["verified"])
        self.assertIn("share_class_income_mismatch", result["reason"])

    def test_issuer_mismatch_rejected(self):
        from invest.brokers.market_data_acquire import verify_alternate_identity

        result = verify_alternate_identity("iShares Core Gold ETC", {"currency": "EUR", "long_name": "Xtrackers Physical Gold ETC"}, "EUR")
        self.assertFalse(result["verified"])

    def test_currency_mismatch_rejected(self):
        from invest.brokers.market_data_acquire import verify_alternate_identity

        result = verify_alternate_identity("OM3G", {"currency": "USD", "long_name": "iShares $ Ultrashort Bond UCITS ETF"}, "EUR")
        self.assertFalse(result["verified"])
        self.assertIn("currency_mismatch", result["reason"])
