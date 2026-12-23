"""Bounded, offline-by-default orchestration of the Flex Web Service v3.

Generation and retrieval are separate so a caller can retain the private
reference and resume retrieval without generating a second report. This module
does not provide cross-process pacing or enable live transport.
"""

from __future__ import annotations

import hashlib
import math
import time
from collections.abc import Callable

from .errors import (
    BrokerAuthenticationError,
    BrokerConfigurationError,
    BrokerError,
    BrokerHttpError,
    BrokerPendingReportError,
    BrokerPermissionError,
    BrokerRateLimitError,
    BrokerReportIncompleteError,
    BrokerUnavailableError,
)
from .http import BrokerHttpClient
from .ibkr_parser import FlexEnvelope, parse_flex_xml
from .security import EndpointAllowlist

_HOST = "ndcdyn.interactivebrokers.com"
_BASE = "/AccountManagement/FlexWebService/"
_SEND = _BASE + "SendRequest"
_GET = _BASE + "GetStatement"
_PENDING = {"1004", "1005", "1006", "1007", "1008", "1019", "1021"}
_AUTH = {"1011", "1012", "1013", "1015"}
_CONFIG = {"1010", "1014", "1016", "1017", "1020"}


class FlexPendingError(BrokerPendingReportError):
    """Polling expired; reference_code remains available privately to resume."""

    def __init__(self, reference_code: str) -> None:
        super().__init__("Flex report is not ready within the polling bounds")
        self.reference_code = reference_code


class IbkrFlexClient:
    """Explicitly injected HTTP boundary; credentials are never represented."""

    def __init__(
        self,
        client: BrokerHttpClient,
        token: str,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not token:
            raise BrokerConfigurationError("Flex token is required")
        self._client = client
        self._token = token
        self._clock = clock
        self._sleep = sleep
        self._allowlist = EndpointAllowlist(
            {"GET": [_SEND, _GET]},
            host=_HOST,
            query={_SEND: {"t", "q", "v", "fd", "td", "p"}, _GET: {"t", "q", "v"}},
        )

    def __repr__(self) -> str:
        return "<IbkrFlexClient private>"

    def _request(self, path: str, query: str, *, window: dict | None = None) -> FlexEnvelope:
        params = {"t": self._token, "q": query, "v": "3"}
        if window:
            params.update(window)
        # Budget key is a digest of the token so it never appears in a path.
        budget_key = hashlib.sha256(self._token.encode()).hexdigest()[:32]
        try:
            response = self._client.request(
                "GET",
                f"https://{_HOST}{path}",
                params=params,
                headers={"User-Agent": "financial-analysis-flex/1.0"},
                allowlist=self._allowlist,
                provider="ibkr_flex",
                live=True,
                budget_key=budget_key,
            )
        except BrokerAuthenticationError:
            error = BrokerAuthenticationError("Flex authentication rejected")
        except BrokerPermissionError:
            error = BrokerPermissionError("Flex access denied")
        except BrokerRateLimitError:
            error = BrokerRateLimitError("Flex service pacing limit reached")
        except BrokerHttpError as exc:
            error = self._http_error(exc.status)
        except Exception:  # pylint: disable=broad-exception-caught
            error = BrokerUnavailableError("Flex request or response failed")
        else:
            if response.status != 200:
                raise self._http_error(response.status)
            try:
                return parse_flex_xml(response.body)
            except Exception:  # pylint: disable=broad-exception-caught
                error = BrokerUnavailableError("Flex request or response failed")
        # Raise outside the handler so raw exceptions are not retained as context.
        raise error from None

    @staticmethod
    def _http_error(status: int | None) -> BrokerError:
        if status == 401:
            return BrokerAuthenticationError("Flex authentication rejected")
        if status == 403:
            return BrokerPermissionError("Flex access denied")
        if status == 429:
            return BrokerRateLimitError("Flex service pacing limit reached")
        return BrokerUnavailableError("Flex HTTP request failed")

    @staticmethod
    def _raise_error(code: str | None) -> None:
        if code in {"1018", "1025"}:
            raise BrokerRateLimitError("Flex service pacing limit reached")
        if code in _AUTH:
            raise BrokerAuthenticationError("Flex authentication or access rejected")
        if code in _CONFIG:
            raise BrokerConfigurationError("Flex request configuration or reference is invalid")
        if code in {"1001", "1009"}:
            raise BrokerUnavailableError("Flex service is temporarily unavailable")
        raise BrokerError("Flex service returned an error")

    def send_request(self, query_id: str, *, from_date: str | None = None, to_date: str | None = None, period_days: int | None = None) -> str:
        """Request generation and return its private reference, not a report.

        ``from_date``/``to_date`` (YYYYMMDD) must be supplied together; ``period_days``
        (1-365) is an alternative that cannot be combined with an explicit range.
        """
        if not query_id:
            raise BrokerConfigurationError("Flex query ID is required")
        window = None
        if from_date or to_date:
            if not (from_date and to_date) or period_days is not None:
                raise BrokerConfigurationError("Flex date range requires both from and to, and no period")
            window = {"fd": from_date, "td": to_date}
        elif period_days is not None:
            window = {"p": str(period_days)}
        envelope = self._request(_SEND, query_id, window=window)
        if envelope.kind == "error":
            self._raise_error(envelope.error_code)
        if envelope.kind != "reference" or not envelope.reference_code:
            raise BrokerReportIncompleteError("Unexpected Flex generation response")
        return envelope.reference_code

    def get_statement(
        self,
        reference_code: str,
        *,
        max_attempts: int = 5,
        interval_seconds: float = 6.1,
        timeout_seconds: float = 60.0,
    ) -> FlexEnvelope:
        """Poll a previously generated report within attempt and time bounds.

        The timeout bounds scheduling, not the duration of a transport call;
        transport-level connect/read timeouts are the client's responsibility.
        Pending responses use exponential delays capped at 30 seconds or the
        initial interval, whichever is greater.
        The returned envelope is not a certified complete account snapshot.
        """
        if not reference_code:
            raise BrokerConfigurationError("Flex reference is required")
        if not isinstance(max_attempts, int) or isinstance(max_attempts, bool) or not 1 <= max_attempts <= 100:
            raise BrokerConfigurationError("Invalid Flex polling bounds")
        if not math.isfinite(interval_seconds) or not 1 <= interval_seconds <= 600:
            raise BrokerConfigurationError("Invalid Flex polling bounds")
        if not math.isfinite(timeout_seconds) or not 0 < timeout_seconds <= 600:
            raise BrokerConfigurationError("Invalid Flex polling bounds")
        deadline = self._clock() + timeout_seconds
        delay = interval_seconds
        max_delay = max(30.0, interval_seconds)
        for attempt in range(max_attempts):
            if self._clock() >= deadline:
                break
            envelope = self._request(_GET, reference_code)
            if envelope.kind == "report":
                return envelope
            if envelope.kind != "error":
                raise BrokerReportIncompleteError("Unexpected Flex retrieval response")
            if envelope.error_code not in _PENDING:
                self._raise_error(envelope.error_code)
            if attempt + 1 == max_attempts:
                break
            remaining = deadline - self._clock()
            if remaining <= delay:
                break
            self._sleep(delay)
            delay = min(delay * 2, max_delay)
        raise FlexPendingError(reference_code)
