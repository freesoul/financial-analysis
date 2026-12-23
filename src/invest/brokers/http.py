"""Offline-by-default broker transport boundary; no built-in network implementation."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .errors import BrokerError, BrokerHttpError, BrokerUnavailableError
from .policies import BROKER_ENDPOINTS
from .security import EndpointAllowlist, redact_url


@dataclass
class BrokerHttpResponse:
    """Response payload is deliberately excluded from object representation."""

    method: str
    url: str
    status: int
    headers: dict[str, str] = field(repr=False)
    body: bytes = field(repr=False)
    retrieved_at: datetime
    provider: str
    attempts: int = 1
    from_cache: bool = False

    def text(self) -> str:
        """Decode the private response for the caller."""
        return self.body.decode("utf-8", errors="replace")

    def json(self):
        """Decode JSON without leaking payload through a parse error."""
        try:
            return json.loads(self.body)
        except (UnicodeDecodeError, ValueError):
            raise BrokerError("invalid broker JSON response") from None

    def metadata(self) -> dict:
        """Return only non-sensitive acquisition metadata."""
        return {
            "method": self.method,
            "url": self.url,
            "status": self.status,
            "provider": self.provider,
            "retrieved_at": self.retrieved_at.isoformat(),
            "attempts": self.attempts,
            "from_cache": False,
            "body_bytes": len(self.body),
        }


class BrokerTransport(Protocol):
    """Explicitly injected transport, intended for synthetic offline tests."""

    def request(self, method: str, url: str, headers: dict[str, str], body: bytes | None, connect_timeout: float, read_timeout: float) -> tuple[int, dict[str, str], bytes]:
        """Return status, response headers, and body."""
        ...


class UrllibBrokerTransport:
    """Network transport is not available in the offline scaffold."""

    def __init__(self, *, ca_bundle: str | None = None, allow_insecure_localhost_http: bool = False) -> None:
        if ca_bundle or allow_insecure_localhost_http:
            raise BrokerError("network transport is unavailable")

    def request(self, method: str, url: str, headers: dict[str, str], body: bytes | None, connect_timeout: float, read_timeout: float) -> tuple[int, dict[str, str], bytes]:
        """Never open a connection."""
        raise BrokerUnavailableError("broker network transport is disabled")


class BrokerHttpClient:
    """Require both a fixed provider allowlist and an explicit caller allowlist."""

    def __init__(self, transport: BrokerTransport | None = None) -> None:
        self.transport = transport
        self.request_log: list[dict] = []

    def request(
        self,
        method: str,
        url: str,
        *,
        params: dict | None = None,
        headers: dict[str, str] | None = None,
        allowlist: EndpointAllowlist | None = None,
        provider: str = "ibkr_flex",
        live: bool = False,
        **_options,
    ) -> BrokerHttpResponse:
        """Use a synthetic injected transport only; live requests are unavailable.

        Live pacing requires a shared, cross-process atomic budget ledger.  Until
        that boundary exists, an opt-in must not silently use an injected
        transport without pacing.
        """
        if live:
            raise BrokerUnavailableError("live broker transport is disabled")
        rule = BROKER_ENDPOINTS.get(provider)
        if rule is None or allowlist is None:
            raise PermissionError("broker endpoint is not allowlisted")
        fixed = EndpointAllowlist({"GET": rule["paths"]}, host=rule["host"], query=rule["query"])
        fixed.require_allowed(method, url)
        allowlist.require_allowed(method, url)
        built_url = self._build_url(url, params)
        fixed.require_allowed(method, built_url)
        allowlist.require_allowed(method, built_url)
        if provider == "ibkr_flex":
            self._validate_flex_window(built_url)
        if any(name.lower() in {"cookie", "set-cookie"} for name in (headers or {})):
            raise PermissionError("broker cookie headers are not supported")
        if self.transport is None:
            raise BrokerUnavailableError("broker network transport is disabled")
        try:
            status, _, body = self.transport.request(method, built_url, dict(headers or {}), None, 15.0, 60.0)
        except Exception:  # pylint: disable=broad-exception-caught
            raise BrokerUnavailableError("broker transport failed") from None
        response = BrokerHttpResponse(method, redact_url(built_url), int(status), {}, body, datetime.now(UTC), provider)
        self.request_log.append({"method": method, "url": response.url, "status": response.status})
        if not 200 <= response.status < 300:
            raise BrokerHttpError("broker endpoint returned an error", status=response.status)
        return response

    @staticmethod
    def _validate_flex_window(url: str) -> None:
        """Reject unsupported or inconsistent Flex report date windows."""
        parts = urlsplit(url)
        values = dict(parse_qsl(parts.query, keep_blank_values=True))
        period, start, end = values.get("p"), values.get("fd"), values.get("td")
        try:
            if bool(start) != bool(end) or (period is not None and start is not None):
                raise ValueError
            if period is not None and (not period.isascii() or not period.isdigit() or not 1 <= int(period) <= 365):
                raise ValueError
            if start is not None:
                if any(len(value) != 8 or not value.isascii() or not value.isdigit() for value in (start, end)):
                    raise ValueError
                first = datetime.strptime(start, "%Y%m%d").date()
                last = datetime.strptime(end, "%Y%m%d").date()
                if not 0 <= (last - first).days <= 365:
                    raise ValueError
        except (ValueError, TypeError):
            raise PermissionError("broker endpoint is not allowlisted") from None

    @staticmethod
    def _build_url(url: str, params: dict | None) -> str:
        if not params:
            return url
        try:
            parts = urlsplit(url)
            query = parse_qsl(parts.query, keep_blank_values=True)
            query.extend((str(key), str(value)) for key, value in params.items() if value is not None)
            return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))
        except ValueError:
            raise PermissionError("broker endpoint is not allowlisted") from None
