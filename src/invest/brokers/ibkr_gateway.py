"""Explicitly opted-in, read-only access to a local IBKR Client Portal Gateway.

The Gateway must already be running and the user must authenticate manually.
The API session token is obtained only from tickle and remains in memory.
"""

from __future__ import annotations

import base64
import hashlib
import http.client
import json
import re
import socket
import time
from datetime import UTC, datetime
from http.cookies import SimpleCookie
from urllib.parse import urlsplit

from .base import Acquisition
from .config import _gateway_url
from .errors import BrokerAuthenticationError, BrokerConfigurationError, BrokerError, BrokerRateLimitError, BrokerReportIncompleteError, BrokerUnavailableError
from .ibkr_gateway_normalize import normalize_account
from .policies import IBKR_GATEWAY_POLICY
from .security import assert_tls_verification_enabled, configured_tls_context

_ACCOUNT = r"[A-Za-z0-9_-]{1,64}"
_PATH = re.compile(rf"/v1/api/portfolio/{_ACCOUNT}/(?:meta|summary|ledger|positions/(?:0|[1-9][0-9]{{0,5}}))\Z")
_HISTORY_PATH = re.compile(r"/v1/api/iserver/account/(?:trades|orders)\Z")
_TOKEN = re.compile(r"[A-Za-z0-9._~+/=-]{1,1024}\Z")
_SESSION_GUIDANCE = "IBKR Gateway session is unavailable or expired; log in manually at the configured localhost Gateway page until 'Client login succeeds', then retry."
_MAX_RESPONSE = 16 * 1024 * 1024
_MAX_PAGES = 1000


class GatewayAllowlist:
    """Validate each method and URL against the fixed local Gateway routes."""

    def __init__(self, base_url: str):
        self.base_url = _gateway_url(base_url)
        parts = urlsplit(self.base_url)
        self.host = parts.hostname
        self.port = 443 if parts.port is None else parts.port
        self.origin = f"https://{parts.netloc}"

    def url(self, path: str) -> str:
        """Construct an absolute URL; callers must still check the method."""
        return self.origin + path

    def is_allowed(self, method: str, url: str) -> bool:  # pylint: disable=too-many-boolean-expressions,too-many-return-statements
        """Reject anything outside the literal documented read-only routes."""
        try:
            if any(ord(c) < 33 or ord(c) == 127 for c in url) or "?" in url or "#" in url:
                return False
            parts = urlsplit(url)
            port = 443 if parts.port is None else parts.port
            origin_ok = parts.scheme == "https" and parts.hostname == self.host and port == self.port
            if not origin_ok or parts.username is not None or parts.password is not None or parts.query or parts.fragment:
                return False
            if method == "POST":
                return parts.path == "/v1/api/tickle"
            return method == "GET" and (parts.path == "/v1/api/portfolio/accounts" or bool(_PATH.fullmatch(parts.path)) or bool(_HISTORY_PATH.fullmatch(parts.path)))
        except ValueError:
            return False

    def require_allowed(self, method: str, url: str) -> None:
        """Fail closed without disclosing the URL or account identifier."""
        if not self.is_allowed(method, url):
            raise PermissionError("IBKR Gateway endpoint is not allowlisted")


class VerifiedGatewayTransport:
    """Direct loopback HTTPS transport, without redirects, proxies or DNS lookup."""

    def __init__(self, allowlist: GatewayAllowlist, ca_bundle: str | None = None):
        self._allowlist = allowlist
        try:
            self._context = configured_tls_context(ca_bundle)
            assert_tls_verification_enabled(self._context)
        except (OSError, ValueError):
            raise BrokerConfigurationError("IBKR Gateway trusted CA configuration is invalid") from None

    def request(self, method, url, headers, body, connect_timeout, read_timeout):
        """Make one allowlisted request and return private response data."""
        self._allowlist.require_allowed(method, url)
        parts = urlsplit(url)
        # Keep the configured hostname for TLS verification while forcing the
        # actual socket to a literal loopback address, even for localhost.
        target = "127.0.0.1" if parts.hostname == "localhost" else parts.hostname
        connection = http.client.HTTPSConnection(parts.hostname, parts.port or 443, context=self._context, timeout=connect_timeout)
        connection._create_connection = lambda address, timeout, source_address: socket.create_connection(  # pylint: disable=protected-access,unnecessary-lambda-assignment
            (target, address[1]), timeout, source_address
        )
        previous_check = self._context.check_hostname
        # The documented local Gateway certificate is issued by IBKR without a
        # subjectAltName. Certificate-chain verification remains mandatory and
        # is pinned to the explicit loopback address; hostname checking is off
        # solely for this direct, non-proxy connection.
        self._context.check_hostname = False
        try:
            connection.connect()
            if connection.sock is not None:
                connection.sock.settimeout(read_timeout)
            connection.request(method, parts.path, body=body, headers=headers)
            response = connection.getresponse()
            raw = response.read(_MAX_RESPONSE + 1)
            if len(raw) > _MAX_RESPONSE:
                raise BrokerUnavailableError("IBKR Gateway response exceeded the size limit")
            response_headers = {}
            for name in ("Set-Cookie", "Retry-After"):
                values = response.headers.get_all(name)
                if values:
                    response_headers[name] = "\n".join(values)
            return response.status, response_headers, raw
        except (OSError, http.client.HTTPException, ValueError):
            raise BrokerUnavailableError("IBKR Gateway HTTPS request failed") from None
        finally:
            self._context.check_hostname = previous_check
            connection.close()


def _json(raw: bytes):
    try:
        return json.loads(raw)
    except (ValueError, UnicodeError, TypeError):
        raise BrokerReportIncompleteError("IBKR Gateway returned invalid JSON") from None


def _header(headers, name):
    if not isinstance(headers, dict):
        return ""
    return next((value for key, value in headers.items() if isinstance(key, str) and key.lower() == name.lower()), "")


def _session_token(payload, headers):
    token = None
    if isinstance(payload, dict):
        success = payload.get("success")
        value = success.get("value") if isinstance(success, dict) else None
        token = value.get("session") if isinstance(value, dict) else None
        token = token or payload.get("session")
    if isinstance(token, str) and _TOKEN.fullmatch(token):
        return token
    cookie_header = _header(headers, "set-cookie")
    if isinstance(cookie_header, str):
        for line in cookie_header.splitlines():
            cookie = SimpleCookie()
            try:
                cookie.load(line)
            except Exception:  # pylint: disable=broad-exception-caught
                continue
            if "api" in cookie and _TOKEN.fullmatch(cookie["api"].value):
                return cookie["api"].value
    raise BrokerAuthenticationError(_SESSION_GUIDANCE)


def _retry_after(headers):
    value = _header(headers, "retry-after")
    try:
        delay = float(value)
    except (TypeError, ValueError):
        return 5.0
    return delay if 0 <= delay <= 86400 else 5.0


def _contains_token(value, token):
    if isinstance(value, str):
        return token in value
    if isinstance(value, dict):
        return any(_contains_token(key, token) or _contains_token(item, token) for key, item in value.items())
    if isinstance(value, list):
        return any(_contains_token(item, token) for item in value)
    return False


def _requires_brokerage_session(payload) -> bool:
    """Detect an explicit upstream authentication success that still lacks a brokerage session."""
    if not isinstance(payload, dict):
        return False
    iserver = payload.get("iserver")
    auth = iserver.get("authStatus") if isinstance(iserver, dict) else None
    if not isinstance(auth, dict) or auth.get("authenticated") is not True:
        return False
    return auth.get("connected") is False or auth.get("established") is False


class IbkrGatewayClient:
    """Read-only connector; private responses and session tokens are never represented."""

    broker = "ibkr"
    environment = "real"

    def __init__(self, config: dict, *, store, transport=None, clock=time.monotonic, sleep=time.sleep, now=None):
        if config.get("gateway_enabled") is not True:
            raise BrokerConfigurationError("IBKR Gateway is disabled; set IBKR_GATEWAY_ENABLED=true to opt in")
        if store is None:
            raise BrokerConfigurationError("IBKR Gateway requires private storage for shared request pacing")
        self.profile = config.get("profile", "default")
        self._allowlist = GatewayAllowlist(config.get("gateway_url"))
        self._store = store
        self._transport = transport if transport is not None else VerifiedGatewayTransport(self._allowlist, config.get("gateway_ca_bundle"))
        self._clock = clock
        self._sleep = sleep
        self._now = now or (lambda: datetime.now(UTC))
        self._token = None
        # Deliberately independent of the in-memory session token and account IDs.
        self._budget_key = "local-gateway"

    def __repr__(self):
        return "<IbkrGatewayClient private>"

    def _request(self, method: str, path: str, *, authenticated=True):
        url = self._allowlist.url(path)
        self._allowlist.require_allowed(method, url)
        if authenticated and not self._token:
            raise BrokerAuthenticationError(_SESSION_GUIDANCE)
        headers = {"Accept": "application/json", "User-Agent": "invest-ibkr-gateway/1"}
        if authenticated:
            # This Gateway build accepts the in-memory API session token as an
            # api cookie; it is never persisted or included in diagnostics.
            headers["Cookie"] = f"api={self._token}"
        policy = IBKR_GATEWAY_POLICY
        for attempt in range(policy.max_retries + 1):
            status, response_headers, raw = None, {}, b""
            try:
                with self._store.budget_lease("ibkr_gateway", self._budget_key, clock=self._clock, sleep=self._sleep) as lease:
                    if path == "/v1/api/portfolio/accounts":
                        # Reserve the endpoint-specific embargo even if the
                        # connection fails after the request was sent.
                        lease.set_cooldown(5.0)
                    status, response_headers, raw = self._transport.request(method, url, headers, b"" if method == "POST" else None, policy.connect_timeout_seconds, policy.read_timeout_seconds)
                    if status == 429:
                        lease.set_cooldown(_retry_after(response_headers))
            except BrokerError:
                if attempt < policy.max_retries:
                    self._sleep(policy.backoff_base_seconds)
                    continue
                raise BrokerUnavailableError("IBKR Gateway request failed; check the Gateway and trusted CA") from None
            except Exception:  # pylint: disable=broad-exception-caught
                raise BrokerUnavailableError("IBKR Gateway request failed; check the Gateway and trusted CA") from None
            if not isinstance(status, int) or not isinstance(raw, bytes):
                raise BrokerReportIncompleteError("IBKR Gateway returned an invalid response")
            if status in (401, 403):
                self._token = None
                raise BrokerAuthenticationError(_SESSION_GUIDANCE)
            if 200 <= status < 300:
                try:
                    payload = _json(raw)
                except BrokerReportIncompleteError:
                    if method != "POST" or path != "/v1/api/tickle":
                        raise
                    payload = {}
                return payload, response_headers, raw
            if status == 429:
                delay = _retry_after(response_headers)
                if attempt < policy.max_retries and delay <= policy.max_retry_after_seconds:
                    continue
                raise BrokerRateLimitError("IBKR Gateway rate limit reached", retry_after_seconds=delay)
            if status in (500, 502, 503, 504) and attempt < policy.max_retries:
                self._sleep(policy.backoff_base_seconds)
                continue
            raise BrokerUnavailableError("IBKR Gateway endpoint returned an error")
        raise BrokerUnavailableError("IBKR Gateway request failed")

    def _connect(self):
        if self._token is None:
            payload, headers, _ = self._request("POST", "/v1/api/tickle", authenticated=False)
            self._token = _session_token(payload, headers)
            # The proxy session can be valid while the brokerage session is not
            # initialized. Initialize it only once and never via /iserver.
            if _requires_brokerage_session(payload):
                self._request("POST", "/v1/api/portfolio/accounts", authenticated=True)

    def _accounts(self):
        self._connect()
        payload, _, _ = self._request("GET", "/v1/api/portfolio/accounts")
        if not isinstance(payload, list):
            raise BrokerReportIncompleteError("IBKR Gateway account list is incomplete")
        accounts, seen = [], set()
        for row in payload:
            account = row.get("accountId") if isinstance(row, dict) else None
            if not isinstance(account, str) or not re.fullmatch(_ACCOUNT, account) or account in seen:
                raise BrokerReportIncompleteError("IBKR Gateway account list is incomplete")
            seen.add(account)
            accounts.append(row)
        return accounts

    def session_state(self) -> dict:
        """Return safe tickle flags and account count; never the token or IDs."""
        payload, headers, _ = self._request("POST", "/v1/api/tickle", authenticated=False)
        self._token = _session_token(payload, headers)
        auth = {}
        explicit_auth = False
        if isinstance(payload, dict) and isinstance(payload.get("iserver"), dict):
            status = payload["iserver"].get("authStatus")
            if isinstance(status, dict):
                auth = status
                explicit_auth = True
        else:
            for key in ("authenticated", "established", "connected", "competing"):
                if isinstance(payload, dict) and key in payload:
                    auth[key] = payload.get(key)
        state = {
            "session": bool(self._token),
            "authenticated": auth.get("authenticated") is True,
            "established": auth.get("established") is True,
            "connected": auth.get("connected") is True,
            "competing": auth.get("competing") is True,
            "account_count": 0,
        }
        # Account discovery is the only authenticated read needed; during
        # interactive login polling, skip it until the session is established so
        # each poll spends one tickle request instead of exhausting the budget.
        if not explicit_auth or (state["authenticated"] and state["established"]):
            state["account_count"] = len(self._accounts())
        return state

    def test_connection(self):
        """Test only tickle and account discovery; report counts, never IDs."""
        state = self.session_state()
        return {"status": "connected", "read_only": True, "account_count": state["account_count"], "accounts_masked": True}

    def _read_account(self, account):
        account_id = account["accountId"]
        root = f"/v1/api/portfolio/{account_id}"
        payloads, evidence = {}, {}
        for name in ("meta", "summary", "ledger"):
            payloads[name], _, raw = self._request("GET", f"{root}/{name}")
            evidence[name] = base64.b64encode(raw).decode("ascii")
        positions = []
        for page in range(_MAX_PAGES):
            rows, _, raw = self._request("GET", f"{root}/positions/{page}")
            if not isinstance(rows, list) or len(rows) > 100:
                raise BrokerReportIncompleteError("IBKR Gateway position page is incomplete")
            positions.extend(rows)
            evidence[f"positions_{page}"] = base64.b64encode(raw).decode("ascii")
            if len(rows) < 100:
                break
        else:
            raise BrokerReportIncompleteError("IBKR Gateway position pagination limit reached")
        orders = []
        try:
            orders_payload, _, raw = self._request("GET", "/v1/api/iserver/account/orders")
            evidence["orders"] = base64.b64encode(raw).decode("ascii")
            if isinstance(orders_payload, dict) and isinstance(orders_payload.get("orders"), list):
                orders = [row for row in orders_payload["orders"] if isinstance(row, dict) and str(row.get("account", account_id)) == account_id]
            elif isinstance(orders_payload, list):
                orders = [row for row in orders_payload if isinstance(row, dict)]
        except BrokerAuthenticationError:
            raise
        except BrokerError:
            orders = None  # orders unavailable; do not claim completeness
        # Never persist the tickle response, cookies, or a token echoed by a
        # portfolio endpoint. Evidence otherwise contains exact response bytes.
        if self._token and any(self._token.encode() in base64.b64decode(raw) or _contains_token(_json(base64.b64decode(raw)), self._token) for raw in evidence.values()):
            raise BrokerReportIncompleteError("IBKR Gateway response contains session material")
        raw_evidence = json.dumps(evidence, sort_keys=True, separators=(",", ":")).encode()
        now = self._now()
        if not isinstance(now, datetime) or now.utcoffset() is None:
            raise BrokerConfigurationError("IBKR Gateway clock must be timezone-aware")
        timestamp = now.astimezone(UTC).isoformat()
        result = normalize_account(account_id, payloads["meta"], payloads["summary"], payloads["ledger"], positions, evidence=raw_evidence, fetched_at=timestamp, imported_at=timestamp, orders=orders)
        name = "gateway_" + hashlib.sha256(account_id.encode()).hexdigest()[:24]
        return result, (name, raw_evidence, "application/json")

    def fetch(self, start=None, end=None):
        """Fetch independent complete account snapshots without persisting evidence."""
        if start is not None or end is not None:
            raise BrokerConfigurationError("IBKR Gateway only supports current snapshots")
        acquisition = Acquisition()
        for account in self._accounts():
            try:
                result, evidence = self._read_account(account)
            except BrokerAuthenticationError:
                raise
            except (BrokerError, ValueError, TypeError, KeyError):
                acquisition.warnings.append("An account snapshot was incomplete and was skipped; existing holdings remain unchanged.")
                continue
            acquisition.batches.append(result)
            acquisition.evidence.append(evidence)
        return acquisition
