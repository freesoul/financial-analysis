"""7.2E tests: international/partial statement acquisition + verified identifier resolution."""
# pylint: disable=missing-class-docstring, missing-function-docstring, import-outside-toplevel, unused-argument, redefined-outer-name

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from invest.redflags.international_acquisition import IssuerResolver, acquire_statements_only
from invest.redflags.resolution_outcomes import normalise_name


class AdapterResolverTests(unittest.TestCase):
    def test_adapter_delegates_to_classified_service(self):
        registry = {"ASML": {"company_name": "ASML HOLDING NV", "cik": "937966"}}
        with TemporaryDirectory() as d:
            resolver = IssuerResolver(http=None, cache_path=Path(d) / "ids.json")
            with patch.object(resolver._service.clients, "sec_registry", return_value=registry), patch.object(resolver._service.clients, "_name_index", None):
                out = resolver.resolve("ASML", name="ASML Holding NV", symbol="ASML")
            self.assertTrue(out["resolved"])
            self.assertEqual(out["cik"], "937966")
            self.assertEqual(out["ticker"], "ASML")


class NormaliseTests(unittest.TestCase):
    def test_normalise_strips_suffixes_and_punctuation(self):
        self.assertEqual(normalise_name("Coca-Cola Co."), "coca cola")
        self.assertEqual(normalise_name("ASML HOLDING NV"), "asml holding")


class StatementsOnlyTests(unittest.TestCase):
    def test_reuses_cached_analysis_without_network(self):
        with TemporaryDirectory() as d:
            root = Path(d) / "AAPL"
            root.mkdir(parents=True)
            (root / "analysis.json").write_text(json.dumps({"as_of": "2026-12-01", "ticker": "AAPL", "financial_package": {"company_inputs": {"facts": {"revenue": 1}}}}))
            out = acquire_statements_only("AAPL", cik="320193", identity_name="Apple", http=None, as_of="2026-12-23", cache_root=root)
            self.assertEqual(out["source"], "cached_analysis")
            self.assertFalse(out["partial"])

    def test_point_in_time_refuses_later_cached_analysis(self):
        with TemporaryDirectory() as d:
            root = Path(d) / "AAPL"
            root.mkdir(parents=True)
            (root / "analysis.json").write_text(json.dumps({"as_of": "2026-12-23", "ticker": "AAPL"}))
            with patch("invest.redflags.international_acquisition.acquire_financial_package" if False else "builtins.__import__"):
                pass
            # no network in test -> acquisition returns None with an error; the later cache is refused
            out = acquire_statements_only("AAPL", cik="320193", identity_name="Apple", http=None, as_of="2026-12-20", cache_root=root)
            self.assertIsNone(out["analysis"])

    def test_acquire_from_package_builds_statements_only(self):
        package = {
            "company_inputs": {"facts": {"revenue": 100.0}, "history": [{"period_end": "2024-12-31", "metrics": {"revenue": 100.0}}]},
            "financial_data_quality": {"annual_filing": {"form": "20-F"}},
        }
        with (
            TemporaryDirectory() as d,
            patch("invest.redflags.international_acquisition._cached_analysis", return_value=None),
            patch("invest.analysis.financials.acquire_financial_package", return_value=package),
        ):
            out = acquire_statements_only("ASML", cik="937966", identity_name="ASML Holding NV", http=object(), as_of="2026-12-23", cache_root=Path(d) / "ASML")
            self.assertEqual(out["source"], "sec_statements")
            self.assertTrue(out["partial"])
            analysis = out["analysis"]
            self.assertEqual(analysis["mode"], "statements_only")
            self.assertEqual(analysis["financial_package"]["company_inputs"]["facts"]["revenue"], 100.0)
            # persisted for reuse
            self.assertTrue((Path(d) / "ASML" / "analysis.json").is_file())

    def test_no_statements_returns_error(self):
        package = {"company_inputs": {"facts": {}, "history": []}, "financial_data_quality": {}}
        with TemporaryDirectory() as d, patch("invest.analysis.financials.acquire_financial_package", return_value=package):
            out = acquire_statements_only("X", cik="1", identity_name="X", http=object(), as_of="2026-12-23", cache_root=Path(d) / "X")
            self.assertIsNone(out["analysis"])
            self.assertIn("no financial statements", out["error"])


if __name__ == "__main__":
    unittest.main()


if __name__ == "__main__":
    unittest.main()
