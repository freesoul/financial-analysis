"""Milestone 7.2F — ESEF/GLEIF acquisition for non-SEC EU/UK issuers (deterministic fake transport)."""

import json
import unittest
from datetime import UTC, datetime

from invest.data.http import CachedHttpClient
from invest.statements.esef_acquisition import EsefDiscoveryClient, acquire_esef_statements

_ASOF = datetime(2026, 12, 23, tzinfo=UTC)

_XBRL = {
    "facts": {
        "f1": {
            "value": "5000000",
            "decimals": 0,
            "dimensions": {"concept": "ifrs-full:Revenue", "entity": "scheme:5299001OU9CSE29O6S05", "period": "2025-01-01/2025-12-31", "unit": "iso4217:EUR", "language": "en"},
        },
        "f2": {
            "value": "800000",
            "decimals": 0,
            "dimensions": {"concept": "ifrs-full:ProfitLoss", "entity": "scheme:5299001OU9CSE29O6S05", "period": "2025-01-01/2025-12-31", "unit": "iso4217:EUR", "language": "en"},
        },
        "f3": {
            "value": "9000000",
            "decimals": 0,
            "dimensions": {"concept": "ifrs-full:Assets", "entity": "scheme:5299001OU9CSE29O6S05", "period": "2025-12-31", "unit": "iso4217:EUR", "language": "en"},
        },
    }
}


class _Transport:
    def __init__(self, *, gleif_records, filings, add_foreign_period=False):
        self.gleif_records = gleif_records
        self.filings = filings
        self.add_foreign_period = add_foreign_period

    def request(self, method, url, headers, body, timeout):
        if "api.gleif.org" in url:
            return 200, "application/json", json.dumps({"data": self.gleif_records}).encode()
        if "filings.xbrl.org/api/filings" in url:
            return 200, "application/vnd.api+json", json.dumps({"data": self.filings}).encode()
        if url.endswith(".json"):
            return 200, "application/json", json.dumps(_XBRL).encode()
        return 404, "text/plain", b"missing"


def _client(records, filings):
    return CachedHttpClient(transport=_Transport(gleif_records=records, filings=filings), min_interval_seconds=0)


def _gleif(lei, name, country):
    return {"attributes": {"lei": lei, "entity": {"legalName": {"name": name}, "legalAddress": {"country": country}}}}


def _filing(period, json_url="/X/x.json"):
    return {"attributes": {"period_end": period, "country": "GB", "json_url": json_url, "fxo_id": "x", "error_count": 0}}


class LeiResolutionTests(unittest.TestCase):
    def test_prefers_exact_and_parent_form(self):
        records = [
            _gleif("SUB", "Rheinmetall Automotive AG", "DE"),
            _gleif("PARENT", "Rheinmetall Aktiengesellschaft", "DE"),
        ]
        client = EsefDiscoveryClient(_client(records, []))
        info = client.resolve_lei("Rheinmetall Aktiengesellschaft", country="DE")
        self.assertEqual(info["lei"], "PARENT")

    def test_no_records_returns_none(self):
        self.assertIsNone(EsefDiscoveryClient(_client([], [])).resolve_lei("Nothing Ltd"))


class FilingSelectionTests(unittest.TestCase):
    def test_annual_only_and_point_in_time(self):
        filings = [_filing("2026-12-31"), _filing("2025-12-31"), _filing("2025-06-30"), _filing("2024-12-31")]
        client = EsefDiscoveryClient(_client([_gleif("L", "X PLC", "GB")], filings))
        rows = client.list_filings("L", as_of=_ASOF)
        periods = [r["period_end"] for r in rows]
        self.assertNotIn("2026-12-31", periods)  # after as-of cutoff
        self.assertNotIn("2025-06-30", periods)  # not annual (interim)
        self.assertEqual(rows[0]["period_end"], "2025-12-31")
        self.assertTrue(rows[0]["json_url"].startswith("https://filings.xbrl.org/"))


class AcquisitionTests(unittest.TestCase):
    def test_successful_ifrs_acquisition(self):
        records = [_gleif("5299001OU9CSE29O6S05", "Test EU PLC", "GB")]
        http = _client(records, [_filing("2025-12-31")])
        result = acquire_esef_statements(legal_name="Test EU PLC", country="GB", as_of=_ASOF, http=http)
        self.assertEqual(result["source"], "esef_ifrs")
        self.assertEqual(result["period_end"], "2025-12-31")
        self.assertIn("revenue", result["coverage"])
        self.assertIn("profit_loss", result["coverage"])
        self.assertTrue(result["partial"])  # gaps exist (equity_parent/ocf absent)
        self.assertIn("equity_parent", result["gaps"])

    def test_no_filing_reports_unavailable(self):
        records = [_gleif("L", "Test EU PLC", "GB")]
        http = _client(records, [])
        result = acquire_esef_statements(legal_name="Test EU PLC", country="GB", as_of=_ASOF, http=http)
        self.assertIsNone(result["source"])
        self.assertIn("direct-report", result["error"])

    def test_no_lei_reports_unavailable(self):
        http = _client([], [])
        result = acquire_esef_statements(legal_name="Ghost Issuer", as_of=_ASOF, http=http)
        self.assertIsNone(result["source"])
        self.assertIn("LEI", result["error"])


if __name__ == "__main__":
    unittest.main()
