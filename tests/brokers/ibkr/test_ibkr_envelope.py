"""Synthetic offline tests for Flex XML envelope classification."""

import unittest

from invest.brokers.ibkr_parser import FlexXmlError, parse_flex_xml


class FlexEnvelopeTests(unittest.TestCase):
    """Parsing is not a completeness or connectivity assertion."""

    def test_reference_is_not_in_repr(self):
        parsed = parse_flex_xml(b"<FlexStatementResponse><Status>Success</Status><ReferenceCode>12345</ReferenceCode></FlexStatementResponse>")
        self.assertEqual(parsed.kind, "reference")
        self.assertNotIn("12345", repr(parsed))

    def test_xml_error_with_http_success_needs_no_http_status(self):
        parsed = parse_flex_xml(b"<FlexStatementResponse><Status>Fail</Status><ErrorCode>1019</ErrorCode></FlexStatementResponse>")
        self.assertEqual((parsed.kind, parsed.error_code), ("error", "1019"))

    def test_malformed_and_entity_are_rejected(self):
        for content in (b"<FlexQueryResponse>", b'<!DOCTYPE x [<!ENTITY z "x">]><x/>', b"<html/>", "<x/>".encode("utf-16")):
            with self.assertRaises(FlexXmlError):
                parse_flex_xml(content)

    def test_empty_container_is_not_a_certified_empty_account(self):
        parsed = parse_flex_xml(b"<FlexQueryResponse><FlexStatements/></FlexQueryResponse>")
        self.assertEqual(parsed.statements, ())
        self.assertFalse(hasattr(parsed, "complete"))
