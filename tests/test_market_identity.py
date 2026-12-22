import json
import unittest
from datetime import date, datetime, timezone

from invest.config import fixtures_dir
from invest.errors import AmbiguousIdentityError, FxError, IdentityError, ValidationError
from invest.market.identity import IdentityRegistry, Issuer, Listing, Security, validate_listings
from invest.market.lots import HoldingLot, load_lots, value_lots
from invest.market.corporate import FxTable, apply_split, load_corporate_actions


def _payload():
    return json.loads((fixtures_dir() / "identity_registry.json").read_text(encoding="utf-8"))


class IdentityRegistryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.payload = _payload()
        cls.registry = IdentityRegistry.from_dict(cls.payload)
        cls.current = date(2026, 12, 22)

    def test_pilot_issuers_have_lei_for_verified_identities(self):
        pilot = [
            issuer for issuer in self.payload["issuers"]
            if issuer.get("coverage_role") == "pilot"
        ]
        self.assertEqual(len(pilot), 12)
        names = {issuer["name"] for issuer in pilot}
        self.assertIn("Microsoft Corporation", names)
        self.assertIn("Taiwan Semiconductor Manufacturing Company Limited", names)
        self.assertIn(
            "騰訊控股有限公司",
            {issuer["legal_name"] for issuer in self.payload["issuers"]},
        )
        for issuer in pilot:
            self.assertTrue(issuer.get("lei"))
            self.assertEqual(
                self.registry.issuers[issuer["issuer_id"]].lei, issuer["lei"]
            )

    def test_resolve_by_isin_and_ticker_with_venue(self):
        by_isin = self.registry.resolve_by_isin("US5949181045", self.current)
        by_ticker = self.registry.resolve_by_ticker("MSFT", "XNAS", self.current)
        self.assertEqual(by_isin.issuer.issuer_id, by_ticker.issuer.issuer_id)
        self.assertEqual(by_isin.security.security_id, "SEC_MSFT_ORD")
        self.assertEqual(by_isin.listing.mic, "XNAS")
        self.assertEqual(by_isin.listing.currency, "USD")
        self.assertEqual(by_isin.issuer.cik, "0000789019")
        self.assertEqual(by_isin.issuer.lei, "INR2EJN1ERAN0W5ZP974")

    def test_same_security_two_listings_in_two_currencies_is_ambiguous_without_mic(self):
        resolution = self.registry.resolve_by_isin("NL0011585146", self.current)
        self.assertEqual(resolution.security.security_id, "SEC_RACE_ORD")
        self.assertEqual(len(resolution.active_listings), 2)
        self.assertEqual(
            {listing.currency for listing in resolution.active_listings}, {"EUR", "USD"}
        )
        self.assertEqual(
            {listing.mic for listing in resolution.active_listings}, {"XMIL", "XNYS"}
        )
        with self.assertRaises(AmbiguousIdentityError) as context:
            self.registry.resolve_by_ticker("RACE", None, self.current)
        self.assertEqual(len(context.exception.candidates), 2)
        selected = self.registry.resolve_by_ticker("RACE", "XNYS", self.current)
        self.assertEqual(selected.listing.currency, "USD")
        self.assertEqual(selected.security.security_id, "SEC_RACE_ORD")

    def test_depositary_receipt_ratio_and_ordinary_equivalents(self):
        ordinary = self.registry.resolve_by_isin("TW0002330008", self.current)
        adr = self.registry.resolve_by_isin("US8740391003", self.current)
        self.assertEqual(ordinary.issuer.issuer_id, adr.issuer.issuer_id)
        self.assertNotEqual(ordinary.security.security_id, adr.security.security_id)
        self.assertTrue(adr.security.is_depositary_receipt)
        self.assertEqual(adr.security.underlying_security_id, "SEC_TSMC_ORD")
        self.assertEqual(adr.security.ordinary_shares_per_unit, 5.0)
        self.assertAlmostEqual(adr.active_listings[0].ticker, "TSM")
        self.assertEqual(adr.listing.mic, "XNYS")
        self.assertEqual(adr.listing.currency, "USD")
        pair = next(
            pair
            for pair in self.registry._security_listings
            if pair.listing.listing_id == adr.listing.listing_id
        )
        self.assertAlmostEqual(pair.ordinary_equivalents(2.0), 10.0)

    def test_renamed_security_historical_ticker_mapping(self):
        old = self.registry.resolve_by_ticker("FB", "XNAS", date(2022, 1, 3))
        new = self.registry.resolve_by_ticker("META", "XNAS", date(2023, 1, 3))
        self.assertEqual(old.issuer.issuer_id, new.issuer.issuer_id)
        self.assertEqual(old.security.security_id, new.security.security_id)
        self.assertEqual(old.matched_ticker, "FB")
        self.assertEqual(new.matched_ticker, "META")
        with self.assertRaises(IdentityError):
            self.registry.resolve_by_ticker("FB", "XNAS", date(2023, 1, 3))
        with self.assertRaises(IdentityError):
            self.registry.resolve_by_ticker("META", "XNAS", date(2022, 1, 3))
        self.assertEqual(self.registry.issuers["lei:BQ4BKCS1HXDV9HN80Z93"].former_names, ("Facebook Inc",))

    def test_delisted_security_active_before_and_rejected_after(self):
        before = self.registry.resolve_by_ticker("TWTR", "XNYS", date(2021, 12, 31))
        self.assertEqual(before.listing.status, "delisted")
        self.assertIn("listing status is delisted", before.warnings[0])
        with self.assertRaises(IdentityError):
            self.registry.resolve_by_ticker("TWTR", "XNYS", date(2023, 1, 3))

    def test_identity_validation_rejects_duplicates_and_bad_currency(self):
        issuer = Issuer("I", "Name", "Legal", "EUR")
        security = Security("S", "I", "ordinary", "one vote", 1.0, currency="EUR")
        with self.assertRaises(ValidationError):
            validate_listings(
                issuer,
                [security],
                [Listing("L", "S", "T", "XNAS", "usd", "Venue", "XNAS", date(2020, 1, 1))],
            )
        with self.assertRaises(ValidationError):
            validate_listings(
                issuer,
                [security],
                [
                    Listing("L", "S", "T", "XNAS", "USD", "V", "XNAS", date(2020, 1, 1)),
                    Listing("L", "S", "T2", "XNAS", "USD", "V", "XNAS", date(2020, 1, 1)),
                ],
            )


class MarketTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.payload = _payload()
        cls.fx = FxTable.from_dict(cls.payload)
        cls.actions = load_corporate_actions(cls.payload)

    def test_fx_point_in_time_and_inversion(self):
        before = datetime(2026, 12, 18, 15, 30, tzinfo=timezone.utc)
        between = datetime(2026, 12, 21, 14, 0, tzinfo=timezone.utc)
        after = datetime(2026, 12, 21, 15, 30, tzinfo=timezone.utc)
        self.assertAlmostEqual(self.fx.select("EUR", "USD", before).rate, 1.0704)
        self.assertAlmostEqual(self.fx.select("EUR", "USD", between).rate, 1.0704)
        self.assertAlmostEqual(self.fx.select("EUR", "USD", after).rate, 1.0707)
        inverse = self.fx.select("USD", "EUR", after)
        self.assertTrue(inverse.inverted)
        self.assertFalse(inverse.direct)
        self.assertAlmostEqual(inverse.rate, 1.0 / 1.0707)
        self.assertAlmostEqual(self.fx.convert(1070.7, "USD", "EUR", after), 1000.0, places=6)
        self.assertEqual(self.fx.select("EUR", "EUR", after).rate, 1.0)
        with self.assertRaises(FxError):
            self.fx.select("EUR", "USD", datetime(2026, 12, 1, tzinfo=timezone.utc))

    def test_corporate_actions_and_split_adjustment(self):
        types = {action.action_type for action in self.actions}
        self.assertEqual(types, {"ticker_change", "delisting", "split"})
        meta = next(action for action in self.actions if action.action_id == "CA_META_TICKER_2022")
        self.assertEqual((meta.old_ticker, meta.new_ticker), ("FB", "META"))
        self.assertEqual(meta.effective_date, date(2022, 6, 9))
        twitter = next(action for action in self.actions if action.action_id == "CA_TWITTER_DELIST_2022")
        self.assertEqual(twitter.effective_date, date(2022, 10, 28))
        apple = next(action for action in self.actions if action.action_id == "CA_APPLE_SPLIT_2020")
        self.assertEqual(apple.ratio, 4.0)
        quantity, price = apply_split(100.0, 480.0, apple.ratio)
        self.assertAlmostEqual(quantity, 400.0)
        self.assertAlmostEqual(price, 120.0)
        self.assertAlmostEqual(quantity * price, 100.0 * 480.0)
        with self.assertRaises(ValidationError):
            apply_split(-1.0, 10.0, 2.0)
        with self.assertRaises(ValidationError):
            apply_split(1.0, 10.0, 0.0)


class LotsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry_payload = _payload()
        cls.registry = IdentityRegistry.from_dict(cls.registry_payload)
        cls.fx = FxTable.from_dict(cls.registry_payload)
        cls.lots_payload = json.loads(
            (fixtures_dir() / "lots_case.json").read_text(encoding="utf-8")
        )
        cls.as_of = datetime(2026, 12, 22, 0, 0, tzinfo=timezone.utc)

    def test_two_currency_lots_aggregate_once_and_survive(self):
        lots = load_lots(self.lots_payload)
        self.assertEqual(len(lots), 2)
        result = value_lots(
            lots,
            self.lots_payload["prices_local"],
            self.registry,
            self.fx,
            self.as_of,
            reporting_currency="EUR",
        )
        self.assertEqual(result["reporting_currency"], "EUR")
        self.assertEqual(len(result["issuers"]), 1)
        exposure = result["issuers"][0]
        self.assertEqual(exposure["issuer_id"], "lei:549300KB6NK5SBD14S87")
        self.assertAlmostEqual(exposure["ordinary_units"], 200.0)
        self.assertEqual(len(exposure["lots"]), 2)
        self.assertEqual({lot["local_currency"] for lot in exposure["lots"]}, {"TWD", "USD"})
        by_lot = {lot["lot_id"]: lot for lot in exposure["lots"]}
        self.assertAlmostEqual(by_lot["LOT_TSMC_TWD"]["value_local"], 219500.0)
        self.assertAlmostEqual(
            by_lot["LOT_TSMC_TWD"]["value_reporting"],
            219500.0 / 35.338001251221,
            places=6,
        )
        self.assertAlmostEqual(by_lot["LOT_TSM_ADR_USD"]["value_local"], 7160.8)
        self.assertAlmostEqual(
            by_lot["LOT_TSM_ADR_USD"]["value_reporting"], 7160.8 / 1.0707, places=6
        )
        self.assertTrue(by_lot["LOT_TSM_ADR_USD"]["fx_inverted"])
        self.assertTrue(by_lot["LOT_TSMC_TWD"]["fx_inverted"])
        self.assertAlmostEqual(
            exposure["value_reporting"],
            219500.0 / 35.338001251221 + 7160.8 / 1.0707,
            places=6,
        )
        self.assertEqual(
            self.lots_payload["prices_verification"],
            "verified_eodhd_eod_2026-12-21",
        )
        self.assertEqual(
            self.lots_payload["price_sources"]["LST_TSMC_XTAI"]["provider"],
            "EODHD",
        )
        self.assertIn("REDACTED", self.lots_payload["price_sources"]["LST_TSMC_XTAI"]["source_url"])

    def test_missing_price_and_unknown_listing_are_rejected(self):
        lots = [
            HoldingLot("L", "A", "LST_TSMC_XTAI", 1.0),
            HoldingLot("L2", "A", "LST_TSMC_XNYS", 1.0),
        ]
        with self.assertRaises(ValidationError):
            value_lots(
                lots,
                {"LST_TSMC_XTAI": 2195.0},
                self.registry,
                self.fx,
                self.as_of,
            )
        with self.assertRaises(ValidationError):
            value_lots(
                [HoldingLot("L", "A", "NO_SUCH_LISTING", 1.0)],
                {},
                self.registry,
                self.fx,
                self.as_of,
            )


if __name__ == "__main__":
    unittest.main()
