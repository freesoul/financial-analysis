"""7.2E tests: international/partial statement acquisition + verified identifier resolution."""
# pylint: disable=missing-class-docstring, missing-function-docstring, import-outside-toplevel, unused-argument, redefined-outer-name

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from invest.redflags.international_acquisition import IssuerResolver, _normalise_name, acquire_statements_only


class ResolverTests(unittest.TestCase):
    def test_name_match_resolves_unambiguous_sec_filer(self):
        registry = {
            "ASML": {"company_name": "ASML HOLDING NV", "cik": "937966"},
            "ASMLF": {"company_name": "ASML HOLDING NV", "cik": "937966"},
            "KO": {"company_name": "COCA COLA CO", "cik": "21344"},
        }
        with patch("invest.redflags.international_acquisition._sec_registry", return_value=registry), TemporaryDirectory() as d:
            resolver = IssuerResolver(http=object(), cache_path=Path(d) / "ids.json")
            out = resolver.resolve("ASML", name="ASML Holding NV")
            self.assertTrue(out["resolved"])
            self.assertEqual(out["cik"], "937966")
            # ambiguous names are refused, not guessed
            ko = resolver.resolve("KO", name="Coca-Cola", symbol="KO")
            self.assertTrue(ko["resolved"])  # single CIK -> resolved
            self.assertEqual(ko["cik"], "21344")

    def test_ambiguous_name_is_not_resolved(self):
        registry = {
            "AAA": {"company_name": "ACME CORP", "cik": "1"},
            "AAB": {"company_name": "ACME CORP", "cik": "2"},
        }
        with patch("invest.redflags.international_acquisition._sec_registry", return_value=registry), TemporaryDirectory() as d:
            resolver = IssuerResolver(http=object(), cache_path=Path(d) / "ids.json")
            out = resolver.resolve("ACME", name="Acme Corp")
            self.assertFalse(out["resolved"])

    def test_resolution_is_cached_and_negative_cached(self):
        registry = {"AAPL": {"company_name": "APPLE INC", "cik": "320193"}}
        with patch("invest.redflags.international_acquisition._sec_registry", return_value=registry), TemporaryDirectory() as d:
            cache = Path(d) / "ids.json"
            resolver = IssuerResolver(http=object(), cache_path=cache)
            resolver.resolve("AAPL", name="Apple Inc.")
            resolver.resolve("ZZZZ", name="Nobody Ltd")
            # new resolver instances read the persisted cache without re-fetching the registry for
            # already-resolved keys
            self.assertTrue(cache.is_file())
            resolver2 = IssuerResolver(http=object(), cache_path=cache)
            self.assertEqual(resolver2.resolve("AAPL", name="Apple Inc.")["cik"], "320193")
            self.assertFalse(resolver2.resolve("ZZZZ", name="Nobody Ltd")["resolved"])


class NormaliseTests(unittest.TestCase):
    def test_normalise_strips_suffixes_and_punctuation(self):
        self.assertEqual(_normalise_name("Coca-Cola Co."), "coca cola")
        self.assertEqual(_normalise_name("ASML HOLDING NV"), "asml holding")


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


class SymbolMapReuseTests(unittest.TestCase):
    def test_reuses_persisted_symbol_map_without_registry_name_match(self):
        registry = {"NVDA": {"company_name": "NVIDIA CORPORATION", "cik": "1045810"}}
        with (
            patch("invest.redflags.international_acquisition._sec_registry", return_value=registry),
            patch(
                "invest.redflags.international_acquisition._symbol_map_lookup",
                return_value={"ticker": "NVDA", "resolved": True},
            ),
            TemporaryDirectory() as d,
        ):
            resolver = IssuerResolver(http=object(), cache_path=Path(d) / "ids.json")
            out = resolver.resolve("NVD", name="NVD", symbol="NVD")
            self.assertTrue(out["resolved"])
            self.assertEqual(out["cik"], "1045810")
            self.assertEqual(out["source"], "issuer_resolution_cache")
