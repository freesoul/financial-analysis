"""Synthetic, entirely offline Flex v3 workflow tests."""

import traceback
import unittest
from urllib.parse import parse_qs, urlsplit

from invest.brokers.errors import (
    BrokerAuthenticationError,
    BrokerConfigurationError,
    BrokerHttpError,
    BrokerPermissionError,
    BrokerRateLimitError,
    BrokerUnavailableError,
)
from invest.brokers.http import BrokerHttpClient
from invest.brokers.ibkr_flex import FlexPendingError, IbkrFlexClient
from invest.brokers.ibkr_parser import FlexXmlError, parse_flex_xml

TOKEN = "synthetic-token-789"
QUERY = "123456789"
REFERENCE = "987654321"
SUCCESS = b"<FlexStatementResponse><Status>Success</Status><ReferenceCode>987654321</ReferenceCode><Url>https://untrusted.invalid/secret</Url></FlexStatementResponse>"
REPORT = b'<FlexQueryResponse><FlexStatements><FlexStatement accountId="private-account"/></FlexStatements></FlexQueryResponse>'


def failure(code):
    """Produce a response containing untrusted text that must not be surfaced."""
    return f"<FlexStatementResponse><Status>Fail</Status><ErrorCode>{code}</ErrorCode><ErrorMessage>{TOKEN}</ErrorMessage></FlexStatementResponse>".encode()


class FakeTransport:
    """Scripted transport records calls, without opening any sockets."""

    def __init__(self, replies, status=200):
        self.replies = list(replies)
        self.calls = []
        self.status = status

    def request(self, method, url, headers, body, connect_timeout, read_timeout):
        """Record an offline request and return the next synthetic body."""
        self.calls.append((method, url, headers, body, connect_timeout, read_timeout))
        if not self.replies:
            raise AssertionError("Unexpected request")
        return self.status, {}, self.replies.pop(0)


class FakeTime:
    """A deterministic monotonic clock that advances only when sleeping."""

    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def clock(self):
        """Return the simulated time."""
        return self.now

    def sleep(self, seconds):
        """Advance simulated time without blocking."""
        self.sleeps.append(seconds)
        self.now += seconds


class FailingClient:
    """Inject a classified HTTP-client failure with deliberately unsafe text."""

    def __init__(self, error):
        self.error = error
        self.calls = 0

    def request(self, *_args, **_kwargs):
        """Fail without network access."""
        self.calls += 1
        raise self.error


class FlexWorkflowTests(unittest.TestCase):
    """The HTTP client uses the real fixed and caller allowlists."""

    def make_client(self, replies):
        """Construct an isolated synthetic client and its dependencies."""
        transport = FakeTransport(replies)
        clock = FakeTime()
        http = BrokerHttpClient(transport)
        client = IbkrFlexClient(http, TOKEN, clock=clock.clock, sleep=clock.sleep)
        return client, transport, clock, http

    def test_send_then_poll_pending_to_report_and_fixed_endpoints(self):
        client, transport, clock, http = self.make_client([SUCCESS, failure("1019"), REPORT])
        reference = client.send_request(QUERY)
        self.assertEqual(reference, REFERENCE)
        report = client.get_statement(reference)
        self.assertEqual(report.kind, "report")
        self.assertEqual(len(report.statements), 1)
        self.assertFalse(hasattr(report, "complete"))
        self.assertEqual(clock.sleeps, [6.1])
        paths = ["/AccountManagement/FlexWebService/SendRequest", "/AccountManagement/FlexWebService/GetStatement", "/AccountManagement/FlexWebService/GetStatement"]
        for index, (method, url, headers, body, _, _) in enumerate(transport.calls):
            parts = urlsplit(url)
            self.assertEqual((method, parts.scheme, parts.netloc, parts.path), ("GET", "https", "ndcdyn.interactivebrokers.com", paths[index]))
            self.assertEqual(parse_qs(parts.query), {"t": [TOKEN], "q": [QUERY if index == 0 else REFERENCE], "v": ["3"]})
            self.assertIn("User-Agent", headers)
            self.assertIsNone(body)
        for secret in (TOKEN, QUERY, REFERENCE, "private-account"):
            self.assertNotIn(secret, repr(client) + repr(report) + repr(http.request_log))

    def test_exhaustion_reference_can_resume_without_send(self):
        client, transport, clock, _ = self.make_client([failure("1019"), failure("1019"), REPORT])
        with self.assertRaises(FlexPendingError) as caught:
            client.get_statement(REFERENCE, max_attempts=2)
        self.assertEqual(caught.exception.reference_code, REFERENCE)
        self.assertNotIn(REFERENCE, repr(caught.exception))
        self.assertEqual(client.get_statement(caught.exception.reference_code).kind, "report")
        self.assertEqual(clock.sleeps, [6.1])
        self.assertTrue(all(urlsplit(call[1]).path.endswith("/GetStatement") for call in transport.calls))

    def test_deadline_and_attempt_bounds(self):
        client, transport, clock, _ = self.make_client([failure("1019")])
        with self.assertRaises(FlexPendingError):
            client.get_statement(REFERENCE, timeout_seconds=6.1)
        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(clock.sleeps, [])
        for options in ({"max_attempts": 0}, {"max_attempts": 101}, {"interval_seconds": 0}, {"timeout_seconds": float("nan")}):
            with self.subTest(options=options), self.assertRaises(BrokerConfigurationError):
                client.get_statement(REFERENCE, **options)
        self.assertEqual(len(transport.calls), 1)

    def test_xml_errors_are_typed_and_terminal(self):
        for code, error in (
            ("1012", BrokerAuthenticationError),
            ("1015", BrokerAuthenticationError),
            ("1014", BrokerConfigurationError),
            ("1017", BrokerConfigurationError),
            ("1018", BrokerRateLimitError),
        ):
            with self.subTest(code=code):
                client, transport, clock, _ = self.make_client([failure(code)])
                with self.assertRaises(error) as caught:
                    client.get_statement(REFERENCE)
                text = "".join(traceback.format_exception(caught.exception))
                for secret in (TOKEN, QUERY, REFERENCE):
                    self.assertNotIn(secret, text + repr(caught.exception))
                self.assertEqual(len(transport.calls), 1)
                self.assertEqual(clock.sleeps, [])

    def test_malformed_and_transport_exceptions_are_sanitized(self):
        client, _, _, _ = self.make_client([TOKEN.encode()])
        with self.assertRaises(BrokerUnavailableError) as caught:
            client.send_request(QUERY)
        self.assertNotIn(TOKEN, "".join(traceback.format_exception(caught.exception)))
        client, _, _, _ = self.make_client([])
        with self.assertRaises(BrokerUnavailableError) as caught:
            client.get_statement(REFERENCE)
        self.assertNotIn(REFERENCE, "".join(traceback.format_exception(caught.exception)))

    def test_classified_client_and_http_errors_are_sanitized(self):
        unsafe = f"https://example.invalid/?t={TOKEN}&q={QUERY} {REFERENCE}"
        cases = (
            (BrokerAuthenticationError(unsafe), BrokerAuthenticationError),
            (BrokerPermissionError(unsafe), BrokerPermissionError),
            (BrokerRateLimitError(unsafe, retry_after_seconds=12), BrokerRateLimitError),
            (BrokerHttpError(unsafe, status=401), BrokerAuthenticationError),
            (BrokerHttpError(unsafe, status=403), BrokerPermissionError),
            (BrokerHttpError(unsafe, status=429), BrokerRateLimitError),
        )
        for original, expected in cases:
            with self.subTest(error=type(original).__name__, status=getattr(original, "status", None)):
                http = FailingClient(original)
                client = IbkrFlexClient(http, TOKEN)
                with self.assertRaises(expected) as caught:
                    client.get_statement(REFERENCE)
                error = caught.exception
                self.assertIsNone(error.__context__)
                self.assertIsNone(error.__cause__)
                self.assertNotIn("example.invalid", "".join(traceback.format_exception(error)))
                for secret in (TOKEN, QUERY, REFERENCE):
                    self.assertNotIn(secret, repr(error) + str(error))
                self.assertEqual(http.calls, 1)

    def test_exponential_backoff_cap_and_resume(self):
        client, transport, clock, _ = self.make_client([failure("1019")] * 8 + [REPORT])
        with self.assertRaises(FlexPendingError) as caught:
            client.get_statement(REFERENCE, max_attempts=8, interval_seconds=2, timeout_seconds=150)
        self.assertEqual(clock.sleeps, [2, 4, 8, 16, 30, 30, 30])
        self.assertEqual(caught.exception.reference_code, REFERENCE)
        self.assertEqual(client.get_statement(caught.exception.reference_code).kind, "report")
        self.assertEqual(len(transport.calls), 9)
        self.assertTrue(all(urlsplit(call[1]).path.endswith("/GetStatement") for call in transport.calls))

    def test_http_client_status_classification(self):
        for status, expected in ((401, BrokerAuthenticationError), (403, BrokerPermissionError), (429, BrokerRateLimitError)):
            with self.subTest(status=status):
                transport = FakeTransport([TOKEN.encode()], status=status)
                client = IbkrFlexClient(BrokerHttpClient(transport), TOKEN)
                with self.assertRaises(expected) as caught:
                    client.send_request(QUERY)
                self.assertIsNone(caught.exception.__context__)
                self.assertNotIn(TOKEN, "".join(traceback.format_exception(caught.exception)))
                self.assertEqual(len(transport.calls), 1)


class FlexEnvelopeTests(unittest.TestCase):
    """Parsing is not a completeness or connectivity assertion."""

    def test_envelope_classification_and_redaction(self):
        parsed = parse_flex_xml(b"<FlexStatementResponse><Status>Success</Status><ReferenceCode>12345</ReferenceCode></FlexStatementResponse>")
        self.assertEqual(parsed.kind, "reference")
        self.assertNotIn("12345", repr(parsed))
        failed = parse_flex_xml(b"<FlexStatementResponse><Status>Fail</Status><ErrorCode>1019</ErrorCode></FlexStatementResponse>")
        self.assertEqual((failed.kind, failed.error_code), ("error", "1019"))
        empty = parse_flex_xml(b"<FlexQueryResponse><FlexStatements/></FlexQueryResponse>")
        self.assertEqual(empty.statements, ())
        self.assertFalse(hasattr(empty, "complete"))

    def test_malformed_and_entity_are_rejected(self):
        for content in (b"<FlexQueryResponse>", b'<!DOCTYPE x [<!ENTITY z "x">]><x/>', b"<html/>", "<x/>".encode("utf-16")):
            with self.assertRaises(FlexXmlError):
                parse_flex_xml(content)


if __name__ == "__main__":
    unittest.main()
