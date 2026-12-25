import tempfile
import unittest
from pathlib import Path

from invest.analysis.operating_acquisition import acquire_cached_operating_evidence


class OperatingAcquisitionTests(unittest.TestCase):
    def test_cached_filing_windows_preserve_metadata_and_cutoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            url = "https://example.test/filing.htm"
            body = root / "abc.body"
            body.write_text(
                "<html><body><p>Our installed base increased to 42,000 units in 2025, and capacity utilization was 91% in 2025. " + "Operating disclosure context " * 20 + "</p></body></html>",
                encoding="utf-8",
            )
            (root / "abc.json").write_text('{"url":"' + url + '"}', encoding="utf-8")
            doc = {
                "ticker": "TST",
                "identity": {"ticker": "TST"},
                "as_of": "2026-12-31",
                "financial_package": {
                    "company_inputs": {
                        "company_id": "tst",
                        "annual_filing": {"source_url": url, "form": "10-K", "accepted_at": "2026-02-01T00:00:00Z", "report_date": "2025-12-31", "primary_document": "filing.htm"},
                    },
                    "reporting_currency": "USD",
                },
            }
            acquired = acquire_cached_operating_evidence(doc, cache_dir=root, as_of="2026-12-31", ticker="tst")
            self.assertEqual(acquired["diagnostics"]["records"], 1)
            record = acquired["evidence"][0]
            self.assertEqual(record["company_id"], "tst")
            self.assertEqual(record["published_at"], "2026-02-01")
            self.assertEqual(record["metadata"]["period_end"], "2025-12-31")
            self.assertIn(url, record["source_url"])
            # Future cutoff excludes the filing.
            future = acquire_cached_operating_evidence(doc, cache_dir=root, as_of="2026-01-01", ticker="tst")
            self.assertEqual(future["diagnostics"]["records"], 0)


if __name__ == "__main__":
    unittest.main()
