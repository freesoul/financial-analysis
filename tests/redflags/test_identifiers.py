"""Milestone 7.2F — identifier semantics tests (typed identifiers, WKN never a symbol)."""

import unittest

from invest.redflags.identifiers import (
    ABSENT,
    CONFLICT,
    InstrumentIdentifiers,
    from_broker_metadata,
    make_identifier,
    verify_cik,
    verify_figi,
    verify_isin,
    verify_mic,
    verify_wkn,
)


class WknVerificationTests(unittest.TestCase):
    def test_real_wkns_are_valid(self):
        # The user's verified examples: Alphabet Class C WKN A14Y6H; TSMC ADR WKN 909800.
        self.assertTrue(verify_wkn("A14Y6H")["valid"])
        self.assertTrue(verify_wkn("909800")["valid"])
        self.assertEqual(verify_wkn("A14Y6H")["normalised"], "A14Y6H")

    def test_trading_symbol_is_not_a_wkn(self):
        # German exchange *trading symbols* must never be accepted as a WKN.
        for symbol in ("ABEC", "TSFA", "NVD", "MSF", "BRYN"):
            verdict = verify_wkn(symbol)
            self.assertFalse(verdict["valid"], symbol)
            self.assertIn("trading-symbol", verdict["reason"])
            self.assertIsNone(verdict["normalised"])

    def test_wrong_length_and_separators_rejected(self):
        self.assertFalse(verify_wkn("A14Y6")["valid"])
        self.assertFalse(verify_wkn("A14Y6HH")["valid"])
        self.assertFalse(verify_wkn("A1-4Y6")["valid"])
        self.assertFalse(verify_wkn("")["valid"])


class IsinVerificationTests(unittest.TestCase):
    def test_valid_isins(self):
        # User-verified ISINs.
        self.assertTrue(verify_isin("US02079K1079")["valid"])  # Alphabet Class C
        self.assertTrue(verify_isin("US8740391003")["valid"])  # TSMC ADR

    def test_checksum_is_enforced(self):
        self.assertFalse(verify_isin("US02079K1078")["valid"])

    def test_format_rejected(self):
        self.assertFalse(verify_isin("XX123")["valid"])


class OtherVerifierTests(unittest.TestCase):
    def test_figi_cik_mic(self):
        self.assertTrue(verify_figi("BBG006S4LZ33")["valid"])
        self.assertFalse(verify_figi("ABC")["valid"])
        self.assertEqual(verify_cik("0000320193")["normalised"], "320193")
        self.assertFalse(verify_cik("AAPL")["valid"])
        self.assertEqual(verify_mic("XETR")["normalised"], "XETR")
        self.assertFalse(verify_mic("XET")["valid"])


class InstrumentRecordTests(unittest.TestCase):
    def test_trading_symbol_never_becomes_wkn(self):
        record = from_broker_metadata(symbol="ABEC", name="ALPHABET INC-CL C", isin="US02079K1079", wkn_candidates=["ABEC"], exchange="IBIS")
        self.assertIsNone(record.value("wkn"))  # rejected format -> absent
        self.assertEqual(record.value("symbol"), "ABEC")
        self.assertEqual(record.value("isin"), "US02079K1079")
        self.assertEqual(record.confidence(), "high")
        self.assertEqual(record.resolution_identifiers(), {"isin": "US02079K1079"})

    def test_valid_wkn_recorded(self):
        record = from_broker_metadata(symbol="TSFA", wkn="909800", isin="US8740391003")
        self.assertEqual(record.value("wkn"), "909800")
        self.assertTrue(record.verified("wkn"))

    def test_conflict_preserved(self):
        record = InstrumentIdentifiers()
        record.set("isin", "US02079K1079")
        record.add_conflict("isin", "US02079K3059", source="other")
        self.assertEqual(record.get("isin").status, CONFLICT)
        self.assertIn("US02079K3059", record.get("isin").conflicts)

    def test_make_identifier_rejects_unknown_type(self):
        with self.assertRaises(ValueError):
            make_identifier("bogus", "x")

    def test_absent_identifier(self):
        ident = make_identifier("isin", None)
        self.assertEqual(ident.status, ABSENT)
        self.assertIsNone(ident.value)

    def test_adr_identity_kept_separate(self):
        record = InstrumentIdentifiers()
        record.adr = True
        self.assertIn("adr", record.as_dict())


if __name__ == "__main__":
    unittest.main()
