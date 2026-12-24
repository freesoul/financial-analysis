"""Milestone 7.2F — autonomous identification chain tests (Finnhub-first, SEC bounce, guards)."""

import json
import unittest
import urllib.parse
from pathlib import Path
from tempfile import TemporaryDirectory

from invest.data.http import CachedHttpClient
from invest.redflags.issuer_resolution import (
    IssuerResolutionService,
    _is_fund_like_name,
    _pick_finnhub_candidate,
    normalise_venue_to_mic,
    venue_from_suffix,
)
from invest.redflags.resolution_outcomes import ResolutionCache


class _RegistryTransport:
    """A transport that answers SEC ticker registry + Finnhub search + OpenFIGI deterministically.

    No live network. The registry includes the SEC filers the portfolio's ADR lines resolve to.
    """

    def __init__(self, finnhub: dict[str, list[dict]] | None = None):
        self.finnhub = finnhub or {}
        self.calls: list[str] = []

    def request(self, method, url, headers, body, timeout):
        self.calls.append(url)
        if "company_tickers.json" in url:
            registry = {
                "0": {"cik_str": 1652044, "ticker": "GOOG", "title": "Alphabet Inc."},
                "1": {"cik_str": 1046179, "ticker": "TSM", "title": "TAIWAN SEMICONDUCTOR MANUFACTURING CO LTD"},
                "2": {"cik_str": 1067983, "ticker": "BRK-B", "title": "BERKSHIRE HATHAWAY INC"},
                "3": {"cik_str": 1691493, "ticker": "NU", "title": "Nu Holdings Ltd."},
                "4": {"cik_str": 1045810, "ticker": "NVDA", "title": "NVIDIA CORP"},
            }
            return 200, "application/json", json.dumps(registry).encode()
        if "/search" in url:
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get("q", [""])[0]
            items = self.finnhub.get(query.upper(), [])
            return 200, "application/json", json.dumps({"count": len(items), "result": items}).encode()
        if "openfigi" in url:
            return 200, "application/json", json.dumps([{"data": []}]).encode()
        return 404, "text/plain", b"missing"


def _service(transport):
    http = CachedHttpClient(transport=transport, min_interval_seconds=0)
    cache_dir = TemporaryDirectory()
    cache = ResolutionCache(verified_path=Path(cache_dir.name) / "v.json", attempts_path=Path(cache_dir.name) / "a.json")
    service = IssuerResolutionService(http=http, cache=cache, fmp_key=None, openfigi_key="k", finnhub_key="k")
    service._tmp = cache_dir  # keep the temp dir alive for the service lifetime
    return service


class VenueTests(unittest.TestCase):
    def test_venue_mic_mapping(self):
        self.assertEqual(normalise_venue_to_mic("IBIS"), "XETR")
        self.assertEqual(normalise_venue_to_mic("SBF"), "XPAR")
        self.assertEqual(normalise_venue_to_mic("BVME"), "XMIL")
        self.assertIsNone(normalise_venue_to_mic("NOPE"))

    def test_suffix_to_venue(self):
        info = venue_from_suffix("ABEC.DE")
        self.assertEqual(info["mic"], "XETR")
        self.assertEqual(info["country"], "DE")
        self.assertIsNone(venue_from_suffix("AAPL"))


class FundGuardTests(unittest.TestCase):
    def test_fund_names_detected(self):
        for name in ("SS SPDR S&P 500 UCIT ETF ACC", "ISHRS USD TRSY B 7-10YR ETF", "X EUR OVERNIGHT RATE SWAP 1C".replace("X", "XTRACKERS") if False else "WISDOMTREE CORE PHYSICAL GLD"):
            self.assertTrue(_is_fund_like_name(name), name)

    def test_company_names_not_fund(self):
        for name in ("NETFLIX INC", "McDonald's Corp", "ALPHABET INC-CL C"):
            self.assertFalse(_is_fund_like_name(name), name)


class CandidatePickerTests(unittest.TestCase):
    def test_german_venue_beats_us_shell(self):
        # BRYN on IBIS is BERKSHIRE HATHAWAY, not the unrelated US shell BRYN RESOURCES.
        items = [
            {"symbol": "BRYN", "description": "BRYN RESOURCES INC"},
            {"symbol": "BRYN.DE", "description": "BERKSHIRE HATHAWAY INC-CL B"},
        ]
        picked = _pick_finnhub_candidate(items, "BRYN", exchange="IBIS", name="BRYN")
        self.assertEqual(picked["item"]["symbol"], "BRYN.DE")

    def test_leveraged_etp_never_substituted(self):
        items = [
            {"symbol": "NVD", "description": "GRANITESH 2XSHT NVDA ETF-USD", "type": "ETP"},
            {"symbol": "NVD.DE", "description": "NVIDIA CORP", "type": "Common Stock"},
        ]
        picked = _pick_finnhub_candidate(items, "NVD", exchange="IBIS", name="NVD")
        self.assertEqual(picked["item"]["symbol"], "NVD.DE")

    def test_name_like_query_matches_us_primary(self):
        items = [
            {"symbol": "MCD", "description": "McDonald's Corp"},
            {"symbol": "2702.T", "description": "McDonald's Holdings Company Japan Ltd"},
        ]
        picked = _pick_finnhub_candidate(items, "MCDONALD'S", exchange=None, name="McDonald's")
        self.assertEqual(picked["item"]["symbol"], "MCD")


class ChainTests(unittest.TestCase):
    def test_adr_symbol_resolves_to_sec_issuer(self):
        transport = _RegistryTransport({"ABEC": [{"symbol": "ABEC.DE", "description": "ALPHABET INC-CL C", "type": "Common Stock"}]})
        outcome = _service(transport).resolve(key="ABEC", symbol="ABEC", name="ABEC", exchange="IBIS")
        self.assertTrue(outcome.resolved)
        self.assertEqual(outcome.cik, "1652044")
        self.assertEqual(outcome.ticker, "GOOG")

    def test_truncated_adr_description_fuzzy_matches(self):
        transport = _RegistryTransport({"TSFA": [{"symbol": "TSFA.F", "description": "TAIWAN SEMICONDUCTOR-SP AD", "type": "ADR"}]})
        outcome = _service(transport).resolve(key="TSFA", symbol="TSFA", name="TSFA", exchange="FWB")
        self.assertTrue(outcome.resolved)
        self.assertEqual(outcome.cik, "1046179")

    def test_fund_listing_stays_non_sec(self):
        transport = _RegistryTransport({"SPYL": [{"symbol": "SPYL.DE", "description": "SS SPDR S&P 500 UCIT ETF ACC", "type": "ETP"}]})
        outcome = _service(transport).resolve(key="SPYL", symbol="SPYL", name="SPYL", exchange="IBIS2")
        self.assertTrue(outcome.resolved)
        self.assertIsNone(outcome.cik)  # never matched to an operating-company SEC filer
        self.assertEqual(outcome.basis, "finnhub_fund_listed")

    def test_nu_brand_resolves(self):
        transport = _RegistryTransport({"M1Z": [{"symbol": "M1Z.F", "description": "NU HOLDINGS LTD/CAYMAN ISL-A", "type": "Common Stock"}]})
        outcome = _service(transport).resolve(key="M1Z", symbol="M1Z", name="M1Z", exchange="FWB")
        self.assertTrue(outcome.resolved)
        self.assertEqual(outcome.cik, "1691493")


if __name__ == "__main__":
    unittest.main()
