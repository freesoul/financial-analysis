"""Tests for HTTP caching, providers and SEC normalization."""

import json
import tempfile
import unittest
from datetime import UTC, date, datetime
from pathlib import Path

from invest.config import fixtures_dir
from invest.data.http import CachedHttpClient
from invest.data.providers import EcbFxCsvClient, GleifClient, OpenFigiClient
from invest.data.sec import (
    SecCompanySnapshot,
    SecEdgarClient,
    companyfacts_url,
    filing_document_url,
    padded_cik,
    reconcile_balance_sheet,
    submissions_url,
)
from invest.errors import ProviderError, ValidationError


class FakeTransport:
    """Deterministic in-memory HTTP transport for tests."""

    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def request(self, method, url, headers, body, _timeout):
        """Execute an HTTP request through the transport."""
        self.calls.append((method, url, headers, body))
        if url not in self.responses:
            return 404, "text/plain", b"missing"
        status, content_type, payload = self.responses[url]
        if isinstance(payload, (dict, list)):
            payload = json.dumps(payload).encode("utf-8")
        elif isinstance(payload, str):
            payload = payload.encode("utf-8")
        return status, content_type, payload


class NetTests(unittest.TestCase):
    """Tests for HTTP caching and URL redaction."""

    def test_cached_http_repeat_makes_zero_external_calls(self):
        transport = FakeTransport({})
        url = "https://example.test/data.json"
        transport.responses[url] = (200, "application/json", {"ok": True})
        now = datetime(2026, 12, 22, 10, 0, tzinfo=UTC)
        with tempfile.TemporaryDirectory() as tmp:
            client = CachedHttpClient(
                transport=transport,
                cache_dir=Path(tmp),
                min_interval_seconds=0,
                clock=lambda: now,
            )
            first = client.get_json(url)
            self.assertEqual(first, {"ok": True})
            self.assertEqual(client.external_calls, 1)
            self.assertEqual(client.cache_hits, 0)
            second = client.get_json(url)
            self.assertEqual(second, {"ok": True})
            self.assertEqual(client.external_calls, 1)
            self.assertEqual(client.cache_hits, 1)
            self.assertEqual(len(transport.calls), 1)
            self.assertEqual(len(client.get(url).sha256), 64)
        fresh = CachedHttpClient(
            transport=FakeTransport({url: (200, "application/json", {"other": True})}),
            cache_dir=None,
            min_interval_seconds=0,
        )
        self.assertEqual(fresh.get_json(url), {"other": True})

    def test_http_error_surfaces_provider_error(self):
        url = "https://example.test/bad.json"
        transport = FakeTransport({url: (500, "text/plain", "boom")})
        client = CachedHttpClient(transport=transport, min_interval_seconds=0)
        with self.assertRaises(ProviderError):
            client.get_json(url)

    def test_tampered_cache_body_is_not_used(self):
        url = "https://example.test/tamper.json"
        transport = FakeTransport({url: (200, "application/json", {"v": 1})})
        with tempfile.TemporaryDirectory() as tmp:
            client = CachedHttpClient(
                transport=transport,
                cache_dir=Path(tmp),
                min_interval_seconds=0,
            )
            client.get(url)
            body_files = list(Path(tmp).glob("*.body"))
            self.assertEqual(len(body_files), 1)
            body_files[0].write_bytes(b"tampered")
            transport.responses[url] = (200, "application/json", {"v": 2})
            result = client.get(url)
            self.assertEqual(json.loads(result.body), {"v": 2})
            self.assertFalse(result.from_cache)
            self.assertEqual(client.external_calls, 2)

    def test_provider_parsers_use_recorded_real_response_shapes(self):
        gleif_url = "https://api.gleif.org/api/v1/lei-records/INR2EJN1ERAN0W5ZP974"
        openfigi_url = "https://api.openfigi.com/v3/mapping"
        sec_data = json.loads((fixtures_dir() / "sec_msft.json").read_text(encoding="utf-8"))
        responses = {
            gleif_url: (
                200,
                "application/vnd.api+json",
                {
                    "data": {
                        "attributes": {
                            "lei": "INR2EJN1ERAN0W5ZP974",
                            "entity": {
                                "legalName": {"name": "MICROSOFT CORPORATION"},
                                "jurisdiction": "US-WA",
                                "status": "ACTIVE",
                                "legalAddress": {"country": "US"},
                            },
                            "registration": {"status": "ISSUED"},
                        }
                    }
                },
            ),
            openfigi_url: (
                200,
                "application/json",
                [
                    {
                        "data": [
                            {
                                "ticker": "MSFT",
                                "exchCode": "US",
                                "securityType": "Common Stock",
                                "marketSector": "Equity",
                                "figi": "BBG000BPH459",
                                "compositeFIGI": "BBG000BPH459",
                                "shareClassFIGI": "BBG001S5TD05",
                            }
                        ]
                    }
                ],
            ),
            "https://data-api.ecb.europa.eu/service/data/EXR/D.USD.EUR.SP00.A?lastNObservations=5&format=csvdata": (
                200,
                "text/csv",
                ("KEY,FREQ,CURRENCY,CURRENCY_DENOM,EXR_TYPE,EXR_SUFFIX,TIME_PERIOD,OBS_VALUE\nEXR.D.USD.EUR.SP00.A,D,USD,EUR,SP00,A,2026-12-18,1.0704\n"),
            ),
            submissions_url("0000789019"): (
                200,
                "application/json",
                sec_data["submissions"],
            ),
            companyfacts_url("0000789019"): (
                200,
                "application/json",
                sec_data["companyfacts"],
            ),
        }
        transport = FakeTransport(responses)
        http = CachedHttpClient(transport=transport, min_interval_seconds=0)
        lei_result, _ = GleifClient(http).fetch_lei("INR2EJN1ERAN0W5ZP974")
        self.assertEqual(lei_result["legal_name"], "MICROSOFT CORPORATION")
        self.assertEqual(lei_result["registration_status"], "ISSUED")
        mapping, _ = OpenFigiClient(http, api_key="test-key").map_isin("US5949181045")
        self.assertEqual(mapping["result_count"], 1)
        self.assertEqual(mapping["candidates"][0]["share_class_figi"], "BBG001S5TD05")
        self.assertIn("X-OPENFIGI-APIKEY", transport.calls[-1][2])
        rates, _ = EcbFxCsvClient(http).fetch_eurusd()
        self.assertEqual(rates[0]["rate"], 1.0704)
        probe = SecEdgarClient(http).probe("0000789019")
        self.assertEqual(probe["submissions_status"], 200)
        self.assertEqual(probe["companyfacts_status"], 200)
        self.assertTrue(probe["core_fields"]["revenue"])
        self.assertTrue(probe["core_fields"]["assets"])

    def test_sec_probe_handles_missing_companyfacts(self):
        url = submissions_url("0001436949")
        facts_url = companyfacts_url("0001436949")
        transport = FakeTransport(
            {
                url: (
                    200,
                    "application/json",
                    {"cik": "0001436949", "name": "HERMES", "filings": {"recent": {"form": []}}},
                ),
                facts_url: (404, "text/plain", "missing"),
            }
        )
        http = CachedHttpClient(transport=transport, min_interval_seconds=0)
        probe = SecEdgarClient(http).probe("0001436949")
        self.assertEqual(probe["companyfacts_status"], 404)
        self.assertNotIn("core_fields", probe)


class SecTests(unittest.TestCase):
    """Tests for SEC parsing, normalization and point-in-time selection."""

    @classmethod
    def setUpClass(cls):
        cls.snapshot = SecCompanySnapshot.load(fixtures_dir() / "sec_msft.json")
        cls.as_of = datetime(2026, 12, 22, 10, 35, 13, tzinfo=UTC)

    def test_sec_url_and_cik_helpers(self):
        self.assertEqual(padded_cik("789019"), "0000789019")
        self.assertEqual(
            submissions_url("0000789019"),
            "https://data.sec.gov/submissions/CIK0000789019.json",
        )
        self.assertEqual(
            companyfacts_url("0000789019"),
            "https://data.sec.gov/api/xbrl/companyfacts/CIK0000789019.json",
        )
        self.assertEqual(
            filing_document_url("0000789019", "0001193125-26-323660", "msft-20260630.htm"),
            "https://www.sec.gov/Archives/edgar/data/789019/000119312526323660/msft-20260630.htm",
        )

    def test_real_annual_filing_and_normalized_facts(self):
        filing = self.snapshot.latest_filing(self.as_of, forms=("10-K", "20-F"))
        self.assertIsNotNone(filing)
        self.assertEqual(filing.form, "10-K")
        self.assertEqual(filing.accession, "0001193125-26-323660")
        self.assertEqual(filing.report_date, date(2026, 6, 30))
        self.assertEqual(filing.accepted_at, datetime(2026, 7, 29, 20, 8, 1, tzinfo=UTC))
        self.assertEqual(
            filing.source_url,
            "https://www.sec.gov/Archives/edgar/data/789019/000119312526323660/msft-20260630.htm",
        )
        expected = {
            "revenue": 331839.0,
            "net_income": 133749.0,
            "assets": 758376.0,
            "liabilities": 315989.0,
            "equity": 442387.0,
            "operating_cash_flow": 182935.0,
            "cash_and_equivalents": 20935.0,
        }
        selected = {}
        for metric, expected_value in expected.items():
            fact = self.snapshot.select_fact(metric, self.as_of, accession=filing.accession, annual_only=True)
            self.assertIsNotNone(fact, metric)
            self.assertEqual(fact.period_end, date(2026, 6, 30))
            self.assertAlmostEqual(fact.value, expected_value, places=3)
            self.assertEqual(fact.standard_unit, "USD_m")
            self.assertEqual(fact.source_unit, "USD")
            self.assertEqual(fact.scale, 1_000_000.0)
            self.assertEqual(fact.currency, "USD")
            self.assertEqual(fact.form, "10-K")
            self.assertEqual(fact.accession, filing.accession)
            self.assertEqual(fact.available_at, filing.accepted_at)
            self.assertEqual(fact.accounting_basis, "US GAAP")
            self.assertEqual(fact.dimensions, {})
            self.assertEqual(fact.source_url, filing.source_url)
            self.assertAlmostEqual(fact.raw_value, expected_value * 1_000_000, places=0)
            selected[metric] = fact
        self.assertAlmostEqual(selected["revenue"].raw_value, 331839000000.0)
        self.assertEqual(
            selected["revenue"].original_tag,
            "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax",
        )
        self.assertEqual(selected["revenue"].period_start, date(2025, 7, 1))
        self.assertIsNone(selected["assets"].period_start)
        self.assertEqual(selected["assets"].instant, date(2026, 6, 30))

    def test_balance_sheet_reconciles_on_real_facts(self):
        filing = self.snapshot.latest_filing(self.as_of)
        facts = {}
        for metric in ("assets", "liabilities", "equity"):
            facts[metric] = self.snapshot.select_fact(metric, self.as_of, accession=filing.accession, annual_only=True)
        check = reconcile_balance_sheet(facts)
        self.assertTrue(check["passed"])
        self.assertEqual(check["status"], "passed")
        self.assertAlmostEqual(check["difference"], 0.0, places=3)
        self.assertEqual(check["unit"], "USD_m")

    def test_point_in_time_hides_future_filing_and_facts(self):
        early = datetime(2025, 8, 15, tzinfo=UTC)
        before_acceptance = datetime(2026, 7, 29, 19, 0, tzinfo=UTC)
        after_acceptance = datetime(2026, 7, 29, 20, 30, tzinfo=UTC)
        filing_early = self.snapshot.latest_filing(early)
        self.assertEqual(filing_early.accession, "0000950170-25-100235")
        revenue_early = self.snapshot.select_fact("revenue", early, accession=filing_early.accession, annual_only=True)
        self.assertAlmostEqual(revenue_early.value, 281724.0, places=3)
        self.assertIsNone(self.snapshot.select_fact("revenue", early, accession="0001193125-26-323660", annual_only=True))
        self.assertEqual(
            self.snapshot.latest_filing(before_acceptance).accession,
            "0000950170-25-100235",
        )
        self.assertIsNone(self.snapshot.select_fact("revenue", before_acceptance, accession="0001193125-26-323660"))
        filing_after = self.snapshot.latest_filing(after_acceptance)
        self.assertEqual(filing_after.accession, "0001193125-26-323660")
        revenue_after = self.snapshot.select_fact("revenue", after_acceptance, accession=filing_after.accession)
        self.assertAlmostEqual(revenue_after.value, 331839.0, places=3)

    def test_versions_are_preserved_not_overwritten(self):
        versions = self.snapshot.facts_as_of(
            "revenue",
            self.as_of,
            annual_only=True,
        )
        fy2025 = [fact for fact in versions if fact.period_end == date(2025, 6, 30)]
        self.assertGreaterEqual(len({fact.accession for fact in fy2025}), 2)
        self.assertEqual({fact.value for fact in fy2025}, {281724.0})
        self.assertNotEqual(
            min(fact.available_at for fact in fy2025),
            max(fact.available_at for fact in fy2025),
        )

    def test_missing_fact_and_invalid_cutoff(self):
        self.assertIsNone(self.snapshot.select_fact("revenue", datetime(2020, 1, 1, tzinfo=UTC)))
        with self.assertRaises(ValidationError):
            self.snapshot.latest_filing(datetime(2026, 1, 1))
        missing_check = reconcile_balance_sheet({})
        self.assertFalse(missing_check["passed"])
        self.assertEqual(missing_check["status"], "missing_inputs")

    def test_real_primary_document_excerpt_contains_verified_evidence(self):
        primary = self.snapshot.primary_document
        self.assertEqual(primary["accession"], "0001193125-26-323660")
        self.assertEqual(len(primary["full_document_sha256"]), 64)
        excerpt_path = fixtures_dir() / primary["excerpt_file"]
        excerpt = excerpt_path.read_text(encoding="utf-8")
        self.assertIn("MICROSOFT CORPORATION", excerpt)
        self.assertIn("331,839", excerpt)
        self.assertIn("For the Fiscal Year Ended June 30, 2026", excerpt)


if __name__ == "__main__":
    unittest.main()


class SecMjdsFortyFTests(unittest.TestCase):
    """Canadian MJDS filers report annually on 40-F, which must be an accepted annual form."""

    def _snapshot(self):
        payload = {
            "cik": "0000311337",
            "submissions": {
                "filings": {
                    "recent": {
                        "form": ["6-K", "40-F", "6-K"],
                        "accessionNumber": ["1", "2", "3"],
                        "filingDate": ["2026-05-01", "2026-02-26", "2026-01-02"],
                        "reportDate": ["2026-05-01", "2025-12-31", "2026-01-02"],
                        "acceptanceDateTime": ["2026-05-01T10:00:00Z", "2026-02-26T19:51:32Z", "2026-01-02T10:00:00Z"],
                        "primaryDocument": ["a", "su-40f.htm", "c"],
                        "items": ["", "", ""],
                        "isXBRL": [0, 1, 0],
                    }
                }
            },
        }
        return SecCompanySnapshot(payload)

    def test_40f_selected_as_annual_filing(self):
        as_of = datetime(2026, 12, 23, tzinfo=UTC)
        filing = self._snapshot().latest_filing(as_of, forms=("10-K", "20-F", "40-F"))
        self.assertIsNotNone(filing)
        self.assertEqual(filing.form, "40-F")

    def test_default_annual_forms_include_40f(self):
        as_of = datetime(2026, 12, 23, tzinfo=UTC)
        filing = self._snapshot().latest_filing(as_of)
        self.assertIsNotNone(filing)
        self.assertEqual(filing.form, "40-F")
