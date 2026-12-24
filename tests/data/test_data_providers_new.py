"""Offline tests for new Milestone 7.1.3 provider clients and currency evidence."""

import json
import unittest
import urllib.parse
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime

from invest.data.providers import (
    EodhdClient,
    FinnhubClient,
    MarketstackClient,
    currency_unit_certificate,
    eodhd_currency_code_evidence,
)
from invest.errors import ProviderError


@dataclass
class FakeResponse:
    """Minimal HTTP response surface used by provider clients."""

    url: str
    payload: object
    status: int = 200
    sha256: str = "a" * 64
    retrieved_at: datetime = field(default_factory=lambda: datetime(2026, 12, 23, 12, 0, tzinfo=UTC))

    def json(self):
        """Return the decoded payload."""
        return self.payload

    def text(self):
        """Return the payload as text."""
        if isinstance(self.payload, str):
            return self.payload
        return json.dumps(self.payload)


class FakeHttp:
    """Fake cached HTTP client recording GET calls."""

    def __init__(self, response):
        self.response = response
        self.calls = []

    def get(self, url, headers=None):
        """Return the configured response and record the URL."""
        self.calls.append({"url": url, "headers": headers})
        response = self.response(url) if callable(self.response) else self.response
        if isinstance(response, FakeResponse):
            return replace(response, url=response.url or url)
        return FakeResponse(url=url, payload=response)

    def raise_for_status(self, response):
        """Raise ProviderError for non-success statuses."""
        raise ProviderError(f"HTTP {response.status} from {response.url}")


def _query(url: str) -> dict[str, list[str]]:
    return urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)


class EodhdNewEndpointTests(unittest.TestCase):
    """Tests for EODHD symbol list, FX series and intraday chart clients."""

    def test_symbol_list_parses_and_normalizes_items(self):
        payload = [
            {
                "Code": "VOD",
                "Exchange": "LSE",
                "Name": "Vodafone Group PLC",
                "Type": "Common Stock",
                "Isin": "GB00BH4HKS39",
                "Currency": "GBp",
            },
            {
                "Code": "MSFT",
                "Exchange": "US",
                "Name": "Microsoft Corp",
                "Type": "Common Stock",
                "ISIN": "US5949181045",
                "Currency": "USD",
            },
        ]
        http = FakeHttp(FakeResponse(url="", payload=payload))
        result = EodhdClient(http, "secret").symbol_list("LSE")

        url = http.calls[0]["url"]
        self.assertTrue(url.startswith("https://eodhd.com/api/exchange-symbol-list/LSE?"))
        self.assertEqual(_query(url), {"api_token": ["secret"], "fmt": ["json"]})
        self.assertEqual(result["provider"], "EODHD")
        self.assertEqual(result["exchange"], "LSE")
        self.assertEqual(
            result["items"],
            [
                {
                    "code": "VOD",
                    "exchange": "LSE",
                    "name": "Vodafone Group PLC",
                    "type": "Common Stock",
                    "isin": "GB00BH4HKS39",
                    "currency": "GBp",
                },
                {
                    "code": "MSFT",
                    "exchange": "US",
                    "name": "Microsoft Corp",
                    "type": "Common Stock",
                    "isin": "US5949181045",
                    "currency": "USD",
                },
            ],
        )
        self.assertEqual(result["http_status"], 200)
        self.assertEqual(result["sha256"], "a" * 64)
        self.assertTrue(result["retrieved_at"].endswith("Z"))

    def test_symbol_list_non_list_payload_gives_empty_items(self):
        http = FakeHttp(FakeResponse(url="", payload={"error": "not found"}))
        result = EodhdClient(http, "secret").symbol_list("LSE")
        self.assertEqual(result["items"], [])

    def test_symbol_list_non_200_raises_provider_error(self):
        http = FakeHttp(FakeResponse(url="https://eodhd.com/api/x", status=403, payload={}))
        with self.assertRaises(ProviderError):
            EodhdClient(http, "secret").symbol_list("LSE")

    def test_fx_series_uses_concatenated_forex_symbol_and_direction_certificate(self):
        payload = [
            {"date": "2026-12-18", "open": 1.10, "high": 1.11, "low": 1.09, "close": 1.10, "volume": 0},
            {"date": "2026-12-19", "open": 1.11, "high": 1.12, "low": 1.10, "close": 1.105, "volume": 0},
        ]
        http = FakeHttp(FakeResponse(url="", payload=payload))
        result = EodhdClient(http, "secret").fx_series("EURUSD", "2026-12-18", "2026-12-19")

        url = http.calls[0]["url"]
        self.assertTrue(url.startswith("https://eodhd.com/api/eod/EURUSD.FOREX?"))
        self.assertEqual(
            _query(url),
            {
                "api_token": ["secret"],
                "fmt": ["json"],
                "period": ["d"],
                "from": ["2026-12-18"],
                "to": ["2026-12-19"],
            },
        )
        self.assertEqual(result["provider"], "EODHD")
        self.assertEqual(result["symbol"], "EURUSD.FOREX")
        self.assertEqual(result["currency_base"], "EUR")
        self.assertEqual(result["currency_quote"], "USD")
        self.assertEqual(result["quote_convention"], "units_of_quote_per_one_base")
        self.assertEqual(
            result["rows"],
            [
                {"date": "2026-12-18", "close": 1.10},
                {"date": "2026-12-19", "close": 1.105},
            ],
        )
        self.assertEqual(result["http_status"], 200)
        self.assertTrue(result["retrieved_at"].endswith("Z"))

    def test_fx_series_empty_payload_raises_provider_error(self):
        http = FakeHttp(FakeResponse(url="", payload=[]))
        with self.assertRaises(ProviderError):
            EodhdClient(http, "secret").fx_series("EURUSD", "2026-12-18", "2026-12-19")

    def test_intraday_chart_reduces_bars_to_dated_close_points(self):
        payload = [
            {"date": "2026-12-22 14:35:00", "open": 1.0, "high": 1.1, "low": 0.9, "close": 1.05},
            {"date": "2026-12-22 14:40:00", "open": 1.05, "high": 1.1, "low": 1.0, "close": 1.07},
            {"date": "2026-12-23 09:00:00", "open": 1.07, "high": 1.2, "low": 1.0, "close": 1.15},
        ]
        http = FakeHttp(FakeResponse(url="", payload=payload))
        result = EodhdClient(http, "secret").intraday_chart("AAPL.US", 1766400000, 1766486400)

        url = http.calls[0]["url"]
        self.assertTrue(url.startswith("https://eodhd.com/api/intraday/AAPL.US?"))
        self.assertEqual(
            _query(url),
            {
                "api_token": ["secret"],
                "fmt": ["json"],
                "interval": ["5m"],
                "from": ["1766400000"],
                "to": ["1766486400"],
            },
        )
        self.assertEqual(result["provider"], "EODHD")
        self.assertEqual(result["symbol"], "AAPL.US")
        self.assertEqual(
            result["points"],
            [
                {"date": "2026-12-22", "close": 1.05},
                {"date": "2026-12-22", "close": 1.07},
                {"date": "2026-12-23", "close": 1.15},
            ],
        )

    def test_intraday_chart_empty_or_error_payload_gives_no_points(self):
        for payload in ([], {"error": "forbidden"}):
            http = FakeHttp(FakeResponse(url="", payload=payload))
            result = EodhdClient(http, "secret").intraday_chart("AAPL.US", 1, 2, interval="1h")
            self.assertEqual(result["points"], [])
            self.assertEqual(_query(http.calls[0]["url"])["interval"], ["1h"])

    def test_intraday_chart_non_200_raises_provider_error(self):
        http = FakeHttp(FakeResponse(url="https://eodhd.com/api/x", status=429, payload={}))
        with self.assertRaises(ProviderError):
            EodhdClient(http, "secret").intraday_chart("AAPL.US", 1, 2)


class FinnhubNewEndpointTests(unittest.TestCase):
    """Tests for Finnhub symbol lookup and recommendation trends."""

    def test_symbol_lookup_parses_search_result(self):
        payload = {
            "count": 1,
            "result": [
                {
                    "symbol": "AAPL",
                    "displaySymbol": "AAPL",
                    "description": "APPLE INC",
                    "type": "Common Stock",
                }
            ],
        }
        http = FakeHttp(FakeResponse(url="", payload=payload))
        result = FinnhubClient(http, "secret").symbol_lookup("AAPL", "US")

        url = http.calls[0]["url"]
        self.assertTrue(url.startswith("https://finnhub.io/api/v1/search?"))
        self.assertEqual(_query(url), {"token": ["secret"], "q": ["AAPL"], "exchange": ["US"]})
        self.assertEqual(result["provider"], "Finnhub")
        self.assertEqual(result["query"], "AAPL")
        self.assertEqual(
            result["items"],
            [
                {
                    "symbol": "AAPL",
                    "displaySymbol": "AAPL",
                    "description": "APPLE INC",
                    "type": "Common Stock",
                }
            ],
        )
        self.assertEqual(result["http_status"], 200)
        self.assertTrue(result["retrieved_at"].endswith("Z"))

    def test_symbol_lookup_bad_payload_gives_empty_items(self):
        for payload in ([], {"error": "bad"}, {"result": "nope"}):
            http = FakeHttp(FakeResponse(url="", payload=payload))
            result = FinnhubClient(http, "secret").symbol_lookup("AAPL", "US")
            self.assertEqual(result["items"], [])

    def test_symbol_lookup_non_200_raises_provider_error(self):
        http = FakeHttp(FakeResponse(url="https://finnhub.io/api/v1/search", status=401, payload={}))
        with self.assertRaises(ProviderError):
            FinnhubClient(http, "secret").symbol_lookup("AAPL", "US")

    def test_recommendation_trends_parses_rows(self):
        payload = [
            {
                "symbol": "AAPL",
                "period": "2026-12-01",
                "strongBuy": 20,
                "buy": 10,
                "hold": 5,
                "sell": 1,
                "strongSell": 0,
            }
        ]
        http = FakeHttp(FakeResponse(url="", payload=payload))
        result = FinnhubClient(http, "secret").recommendation_trends("AAPL")

        url = http.calls[0]["url"]
        self.assertTrue(url.startswith("https://finnhub.io/api/v1/stock/recommendation?"))
        self.assertEqual(_query(url), {"symbol": ["AAPL"], "token": ["secret"]})
        self.assertEqual(result["provider"], "Finnhub")
        self.assertEqual(result["requested_symbol"], "AAPL")
        self.assertEqual(
            result["rows"],
            [
                {
                    "symbol": "AAPL",
                    "period": "2026-12-01",
                    "strong_buy": 20,
                    "buy": 10,
                    "hold": 5,
                    "sell": 1,
                    "strong_sell": 0,
                }
            ],
        )


class MarketstackNewEndpointTests(unittest.TestCase):
    """Tests for Marketstack EOD history pagination."""

    def test_eod_history_parses_rows_and_pagination(self):
        payload = {
            "pagination": {"limit": 200, "offset": 0, "count": 1, "total": 1},
            "data": [
                {
                    "symbol": "AAPL",
                    "exchange": "XNAS",
                    "date": "2026-12-18T00:00:00+0000",
                    "open": 190.0,
                    "high": 192.0,
                    "low": 189.0,
                    "close": 191.0,
                    "volume": 1000,
                    "adj_close": 191.0,
                }
            ],
        }
        http = FakeHttp(FakeResponse(url="", payload=payload))
        result = MarketstackClient(http, "secret").eod_history(
            ["AAPL", "MSFT"],
            "2026-12-01",
            "2026-12-18",
            limit=200,
        )

        url = http.calls[0]["url"]
        self.assertTrue(url.startswith("https://api.marketstack.com/v1/eod?"))
        self.assertEqual(
            _query(url),
            {
                "access_key": ["secret"],
                "symbols": ["AAPL,MSFT"],
                "date_from": ["2026-12-01"],
                "date_to": ["2026-12-18"],
                "limit": ["200"],
            },
        )
        self.assertEqual(result["provider"], "Marketstack")
        self.assertEqual(
            result["rows"],
            [
                {
                    "symbol": "AAPL",
                    "exchange": "XNAS",
                    "date": "2026-12-18T00:00:00+0000",
                    "open": 190.0,
                    "high": 192.0,
                    "low": 189.0,
                    "close": 191.0,
                    "volume": 1000,
                    "adj_close": 191.0,
                }
            ],
        )
        self.assertEqual(result["pagination"], {"limit": 200, "offset": 0, "count": 1, "total": 1})
        self.assertEqual(result["http_status"], 200)
        self.assertTrue(result["retrieved_at"].endswith("Z"))

    def test_eod_history_bad_payload_gives_empty_rows_and_null_pagination(self):
        for payload in ({"data": "nope"}, []):
            http = FakeHttp(FakeResponse(url="", payload=payload))
            result = MarketstackClient(http, "secret").eod_history(["AAPL"], "2026-12-01", "2026-12-18")
            self.assertEqual(result["rows"], [])
            self.assertIsNone(result["pagination"])

    def test_eod_history_non_200_raises_provider_error(self):
        http = FakeHttp(FakeResponse(url="https://api.marketstack.com/v1/eod", status=500, payload={}))
        with self.assertRaises(ProviderError):
            MarketstackClient(http, "secret").eod_history(["AAPL"], "2026-12-01", "2026-12-18")


class CurrencyEvidenceTests(unittest.TestCase):
    """Tests for currency unit certificate and EODHD currency-code evidence."""

    def test_currency_unit_certificate_major_units(self):
        result = currency_unit_certificate("EUR", [(1.02, 1.0), (0.99, 1.0)])
        self.assertEqual(result["currency"], "EUR")
        self.assertAlmostEqual(result["price_scale_ratio"], 1.005)
        self.assertEqual(result["convention"], "major_units")
        self.assertEqual(result["observations"], 2)
        self.assertEqual(result["method"], "provider_vs_reference_fx_implied_ratio")

    def test_currency_unit_certificate_minor_units(self):
        result = currency_unit_certificate("GBP", [(120.0, 1.2), (118.0, 1.18), (122.0, 1.22)])
        self.assertAlmostEqual(result["price_scale_ratio"], 100.0)
        self.assertEqual(result["convention"], "minor_units")
        self.assertEqual(result["observations"], 3)

    def test_currency_unit_certificate_minor_units_inverse_ratio(self):
        result = currency_unit_certificate("GBP", [(0.01, 1.0)])
        self.assertAlmostEqual(result["price_scale_ratio"], 0.01)
        self.assertEqual(result["convention"], "minor_units")

    def test_currency_unit_certificate_unknown(self):
        result = currency_unit_certificate("JPY", [(150.0, 1.0), (160.0, 1.0), (155.0, 1.0)])
        self.assertAlmostEqual(result["price_scale_ratio"], 155.0)
        self.assertEqual(result["convention"], "unknown")
        self.assertEqual(result["observations"], 3)

    def test_currency_unit_certificate_empty_is_major(self):
        result = currency_unit_certificate("USD", [])
        self.assertIsNone(result["price_scale_ratio"])
        self.assertEqual(result["convention"], "major_units")
        self.assertEqual(result["observations"], 0)

    def test_eodhd_currency_code_evidence_minor_units_gbx(self):
        payload = {
            "items": [
                {"Code": "VODX", "Exchange": "LSE", "Currency": "GBp", "Type": "Common Stock", "Isin": "GB00BH4HKS39", "Name": "Vodafone"},
                {"Code": "RIOX", "Exchange": "LSE", "Currency": "GBP", "Type": "Common Stock", "Isin": "GB0007188757", "Name": "Rio Tinto"},
                {"Code": "BPX", "Exchange": "LSE", "Currency": "GBX", "Type": "Common Stock", "Isin": "GB0007980591", "Name": "BP"},
            ]
        }
        result = eodhd_currency_code_evidence(payload)
        self.assertEqual(result["exchange"], "LSE")
        self.assertEqual(result["observations"], 3)
        self.assertEqual(result["gbp_pence_fraction"], 1.0)
        self.assertEqual(result["convention"], "minor_units_GBX")
        self.assertEqual(len(result["sample"]), 3)
        self.assertEqual(
            result["sample"][0],
            {"code": "VODX", "type": "Common Stock", "isin": "GB00BH4HKS39"},
        )

    def test_eodhd_currency_code_evidence_major_units(self):
        payload = {
            "items": [
                {"Code": "MSFT", "Exchange": "US", "Currency": "USD", "Type": "Common Stock", "Isin": "US5949181045", "Name": "Microsoft"},
                {"Code": "VOD", "Exchange": "LSE", "Currency": "GBP", "Type": "Common Stock", "Isin": "GB00BH4HKS39", "Name": "Vodafone"},
            ]
        }
        result = eodhd_currency_code_evidence(payload)
        self.assertEqual(result["exchange"], "US")
        self.assertEqual(result["observations"], 2)
        self.assertEqual(result["gbp_pence_fraction"], 0.0)
        self.assertEqual(result["convention"], "major_units")

    def test_eodhd_currency_code_evidence_mixed_or_unknown(self):
        payload = {
            "items": [
                {"Code": "VODX", "Exchange": "LSE", "Currency": "GBp", "Type": "Common Stock", "Isin": "GB00BH4HKS39", "Name": "Vodafone"},
                {"Code": "ABCX", "Exchange": "US", "Currency": "USD", "Type": "Common Stock", "Isin": "US0000000001", "Name": "Foreign X"},
            ]
        }
        result = eodhd_currency_code_evidence(payload)
        self.assertEqual(result["observations"], 2)
        self.assertAlmostEqual(result["gbp_pence_fraction"], 1.0)
        self.assertEqual(result["convention"], "mixed_or_unknown")

    def test_eodhd_currency_code_evidence_caps_sample_and_handles_empty(self):
        items = [{"Code": f"T{i}", "Exchange": "US", "Currency": "USD", "Type": "Common Stock", "Isin": f"US{i:010d}", "Name": f"T{i}"} for i in range(7)]
        result = eodhd_currency_code_evidence({"items": items})
        self.assertEqual(result["observations"], 7)
        self.assertEqual(len(result["sample"]), 5)
        self.assertEqual(result["convention"], "major_units")

        empty = eodhd_currency_code_evidence({"items": []})
        self.assertEqual(empty["observations"], 0)
        self.assertIsNone(empty["gbp_pence_fraction"])
        self.assertEqual(empty["sample"], [])
        self.assertEqual(empty["convention"], "major_units")


if __name__ == "__main__":
    unittest.main()


class CredentialSanitizationTests(unittest.TestCase):
    """Regression: provider keys must never appear in returned source_url or exceptions."""

    SECRET = "SECRET-KEY-1234567890"

    def _http(self, payload):
        response = FakeResponse(url=f"https://eodhd.com/api/eod/X?api_token={self.SECRET}&fmt=json", payload=payload)
        return FakeHttp(response), response

    def test_eod_source_url_is_redacted(self):
        http, _ = self._http([{"date": "2026-12-22", "close": 1.0, "adjusted_close": 1.0}])
        result = EodhdClient(http, self.SECRET).eod("X.DE", "2026-12-01", "2026-12-23")
        self.assertNotIn(self.SECRET, result["source_url"])
        self.assertIn("REDACTED", result["source_url"])

    def test_symbol_list_source_url_is_redacted(self):
        http, _ = self._http([{"Code": "XEON", "Exchange": "XETRA", "Currency": "EUR"}])
        result = EodhdClient(http, self.SECRET).symbol_list("XETRA")
        self.assertNotIn(self.SECRET, result["source_url"])

    def test_sanitize_url_handles_all_secret_params(self):
        from invest.data.http import sanitize_url

        for key in ("access_key", "api_token", "apikey", "api_key", "token"):
            url = f"https://x.example/a?{key}={self.SECRET}&y=1"
            self.assertNotIn(self.SECRET, sanitize_url(url))
