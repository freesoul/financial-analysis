"""Milestone 7.5.2 WP4/WP5 — verified issuer identity, dedup and cross-listing reuse tests."""

from __future__ import annotations

import unittest

from invest.redflags.issuer_identity import (
    enrich_issuer_identity,
    load_verified_identities,
    lookup_verified_identity,
)
from invest.redflags.issuer_resolution import _Clients
from invest.redflags.portfolio_service import resolve_positions


class VerifiedIdentityTests(unittest.TestCase):
    """Verified WKN/listing → canonical issuer mappings are reusable and collisions rejected."""

    @classmethod
    def setUpClass(cls):
        cls.identities = load_verified_identities()

    def test_broker_codes_resolve_to_canonical_issuers(self):
        expectations = {
            "A58": ("ELV", "1156039"),
            "MSF": ("MSFT", "789019"),
            "ABEC": ("GOOG", "1652044"),
            "RME": ("RMD", "943819"),
            "HRS": ("LHX", "202058"),
            "FB2A": ("META", "1326801"),
        }
        for code, (ticker, cik) in expectations.items():
            record = lookup_verified_identity({"ticker": code, "symbol": code, "issuer_id": code}, self.identities)
            self.assertIsNotNone(record, code)
            self.assertEqual(record["status"], "verified", code)
            self.assertEqual(record["canonical_ticker"], ticker, code)
            self.assertEqual(record["canonical_cik"], cik, code)

    def test_fund_identity_is_not_research_eligible(self):
        enriched = enrich_issuer_identity(
            {"issuer_id": "C3M", "ticker": "C3M", "symbol": "C3M", "name": "C3M", "research_eligible": True, "asset_class": "equity"},
            self.identities,
        )
        self.assertFalse(enriched["research_eligible"])
        self.assertTrue(enriched.get("fund_like"))
        self.assertEqual((enriched.get("resolved_identity") or {}).get("non_company_kind"), "fund")

    def test_leonardo_spa_fuzzy_match_to_leonardo_drs_is_rejected(self):
        record = self.identities.get("ldo") or {}
        self.assertEqual(record.get("status"), "collision_rejected")
        self.assertIn("fuzzy SEC name collision", record.get("validation_reason") or "")
        self.assertIsNone(record.get("canonical_ticker"))
        self.assertIsNone(record.get("canonical_cik"))
        # The resolver itself must reject the same fuzzy candidate (no future cache poisoning).
        clients = _Clients(http=None, fmp_key=None, openfigi_key=None)
        clients._name_index = {
            "leonardo": [{"cik": "1833756", "ticker": "DRS", "name": "Leonardo DRS, Inc."}],
            "taiwan semiconductor manufacturing": [{"cik": "1046179", "ticker": "TSM", "name": "Taiwan Semiconductor Manufacturing Company Limited"}],
        }
        match = clients.fuzzy_name_match("LEONARDO SPA")
        self.assertIsNone(match)
        # A genuine ADR abbreviation remains acceptable (TSMC description lacks "Manufacturing").
        match_tsm = clients.fuzzy_name_match("TAIWAN SEMICONDUCTOR-SP ADR")
        self.assertIsNotNone(match_tsm)
        self.assertEqual(match_tsm.ticker, "TSM")

    def test_duplicate_listings_are_merged_without_double_counting(self):
        portfolio = {
            "positions": [
                {
                    "issuer_id": "ABEC",
                    "ticker": "ABEC",
                    "symbol": "ABEC",
                    "name": "ABEC",
                    "asset_class": "equity",
                    "market_value_base": 100.0,
                },
                {
                    "issuer_id": "Alphabet",
                    "ticker": "GOOG",
                    "symbol": "GOOG",
                    "name": "Alphabet",
                    "asset_class": "equity",
                    "market_value_base": 200.0,
                },
            ]
        }
        resolved = resolve_positions(portfolio)
        self.assertEqual(len(resolved), 1)
        row = resolved[0]
        self.assertEqual(row["canonical_cik"], "1652044")
        self.assertEqual(row["nav"], 300.0)
        self.assertEqual(row["position_count"], 2)
        self.assertEqual(set(row["issuer_aliases"]), {"ABEC", "GOOG", "Alphabet Inc."})


if __name__ == "__main__":
    unittest.main()
