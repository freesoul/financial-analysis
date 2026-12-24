"""7.2E-J2 tests: local symbol -> ticker resolution (offline, no network)."""
# pylint: disable=missing-class-docstring, missing-function-docstring, import-outside-toplevel, unused-argument, redefined-outer-name

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from invest.redflags import issuer_resolution


class ResolverTests(unittest.TestCase):
    def test_resolves_european_listing_via_cache(self):
        with TemporaryDirectory() as d:
            cache = Path(d) / "map.json"
            cache.write_text(json.dumps({"NVD": {"symbol": "NVD", "ticker": "NVD.DE", "exchange": "XETRA", "name": "NVIDIA Corporation", "resolved": True, "basis": "fmp_search"}}), encoding="utf-8")
            out = issuer_resolution.resolve_local_symbol("NVD", cache_path=cache, allow_network=False)
            self.assertEqual(out["ticker"], "NVD.DE")
            resolve = issuer_resolution.make_resolver(cache_path=cache, allow_network=False)
            self.assertEqual(resolve("NVD"), "NVD.DE")

    def test_unresolved_symbol_stays_unresolved(self):
        with TemporaryDirectory() as d:
            cache = Path(d) / "map.json"
            cache.write_text(json.dumps({"ZZZZ": {"symbol": "ZZZZ", "ticker": None, "resolved": False}}), encoding="utf-8")
            out = issuer_resolution.resolve_local_symbol("ZZZZ", cache_path=cache, allow_network=False)
            self.assertFalse(out["resolved"])
            self.assertIsNone(issuer_resolution.make_resolver(cache_path=cache, allow_network=False)("ZZZZ"))

    def test_european_preferred_and_ambiguous_refused(self):
        with TemporaryDirectory() as d:
            cache = Path(d) / "map.json"

            def fake_search(query, api_key):
                if query == "RACE.MI":
                    return [{"symbol": "RACE.MI", "name": "Ferrari N.V.", "exchange": "MIL"}]
                if query == "ZZZ":
                    return [{"symbol": "ZZZ", "name": "Ambiguous Co", "exchange": "X"}, {"symbol": "ZZZA", "name": "Ambiguous Co", "exchange": "Y"}]
                return []

            with (
                patch.object(issuer_resolution, "_fmp_search", fake_search),
                patch.object(issuer_resolution, "_sec_registry_lookup", return_value=None),
                patch.object(issuer_resolution, "_sec_ticker_for_name", return_value=None),
                patch.dict("os.environ", {"FMP_API_KEY": "dummy"}),
            ):
                race = issuer_resolution.resolve_local_symbol("RACE", cache_path=cache, api_key="dummy")
                self.assertEqual(race["ticker"], "RACE.MI")
                zzz = issuer_resolution.resolve_local_symbol("ZZZ", cache_path=cache, api_key="dummy")
                self.assertFalse(zzz["resolved"])

    def test_company_hint_handles_punctuated_names(self):
        self.assertTrue(issuer_resolution._looks_like_company("Ferrari N.V."))
        self.assertTrue(issuer_resolution._looks_like_company("Leonardo S.p.A."))
        self.assertFalse(issuer_resolution._looks_like_company("Apple"))


if __name__ == "__main__":
    unittest.main()
