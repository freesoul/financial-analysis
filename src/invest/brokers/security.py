"""Fail-closed endpoint validation and conservative diagnostic redaction."""

from __future__ import annotations

import re
import ssl
import uuid
from urllib.parse import parse_qsl, urlsplit

SECRET_QUERY_KEYS = frozenset({"t", "q", "token", "key", "account"})


def is_secret_key(key: str) -> bool:
    """Identify credential and personal identifier fields."""
    compact = re.sub(r"[^a-z0-9]", "", str(key).lower())
    return any(part in compact for part in ("token", "secret", "password", "authorization", "key", "cookie", "session", "credential", "account", "queryid"))


def redact_value(value) -> str:
    """Do not expose secret length or stable fingerprints."""
    return "<redacted>" if value else "<unset>"


def redact_mapping(payload, *, depth: int = 0):
    """Redact arbitrary keys and values, including numeric identifiers."""
    del depth
    if isinstance(payload, dict):
        return {"<redacted>": "<redacted>"} if payload else {}
    if isinstance(payload, (list, tuple)):
        return ["<redacted>"] if payload else []
    return "<redacted>"


def redact_text(text) -> str:
    """Free-form messages cannot be safely distinguished from secrets."""
    return "<redacted>" if text else ""


def redact_url(url: str, *, secret_query_keys: set[str] | None = None) -> str:
    """Omit authority, path, query and fragment; any of these can contain secrets."""
    del secret_query_keys
    return "<redacted-url>" if url else ""


def redact_headers(headers: dict[str, str] | None) -> dict[str, str]:
    """Do not disclose arbitrary header names or values."""
    return {"<redacted>": "<redacted>"} if headers else {}


def safe_error_payload(exc: BaseException) -> dict:
    """Classify exceptions without copying arbitrary exception text."""
    return {"error_type": type(exc).__name__, "message": "<redacted>"}


class EndpointAllowlist:
    """Explicit HTTPS host, port and exact path rules, permitting GET only."""

    def __init__(self, rules: dict[str, list[str]], *, host: str, port: int = 443, query: dict[str, set[str]] | None = None, value_patterns: dict[str, str] | None = None) -> None:
        if not host or not re.fullmatch(r"[a-zA-Z0-9.-]+", host) or not 1 <= port <= 65535:
            raise ValueError("invalid allowlist host or port")
        if set(rules) != {"GET"} or not rules["GET"]:
            raise ValueError("an explicit GET path allowlist is required")
        if any(not path.startswith("/") or any(c in path for c in "?#%\\") or "//" in path or any(p in {".", ".."} for p in path.split("/")) for path in rules["GET"]):
            raise ValueError("allowlist paths must be literal canonical paths")
        self.host = host.lower()
        self.port = port
        self.rules = {"GET": list(rules["GET"])}
        self.query = {path: frozenset(keys) for path, keys in (query or {}).items()}
        if set(self.query) - set(self.rules["GET"]) or any(not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", key) for keys in self.query.values() for key in keys):
            raise ValueError("invalid allowlist query rules")
        # Per-path value patterns may relax the default strict charset (e.g. a
        # comma-separated projection list) while keeping host/path/keys exact.
        self.value_patterns = {path: re.compile(pattern) for path, pattern in (value_patterns or {}).items()}
        if set(self.value_patterns) - set(self.rules["GET"]):
            raise ValueError("invalid allowlist value patterns")

    def is_allowed(self, method: str, url: str) -> bool:  # pylint: disable=too-many-return-statements
        """Reject ambiguous URL encodings, credentials, fragments and host mismatch."""
        try:
            if any(ord(char) < 33 or ord(char) == 127 for char in url):
                return False
            parts = urlsplit(url)
            port = 443 if parts.port is None else parts.port
            pairs = parse_qsl(parts.query, keep_blank_values=True, strict_parsing=True) if parts.query else []
            keys = [key for key, _ in pairs]
            if not (
                method == "GET"
                and parts.scheme == "https"
                and parts.hostname == self.host
                and port == self.port
                and parts.username is None
                and parts.password is None
                and not parts.fragment
                and parts.path in self.rules["GET"]
                and len(keys) == len(set(keys))
                and set(keys) <= self.query.get(parts.path, frozenset())
            ):
                return False
            pattern = self.value_patterns.get(parts.path)
            for key, value in pairs:
                if pattern is not None:
                    if pattern.fullmatch(value) is None:
                        return False
                elif re.fullmatch(r"[A-Za-z0-9._~-]{1,4096}", value) is None:
                    return False
                if key == "v" and value != "3":
                    return False
            return True
        except ValueError:
            return False

    def require_allowed(self, method: str, url: str) -> None:
        """Reject requests without disclosing their URL or method."""
        if not self.is_allowed(method, url):
            raise PermissionError("broker endpoint is not allowlisted")

    def describe(self) -> dict:
        """Return the configured endpoint rules."""
        return {"host": self.host, "port": self.port, "GET": list(self.rules["GET"]), "query": {path: sorted(keys) for path, keys in self.query.items()}}


def new_request_id() -> str:
    """Return a request identifier."""
    return str(uuid.uuid4())


def configured_tls_context(ca_bundle: str | None = None) -> ssl.SSLContext:
    """Create a hostname- and certificate-verifying TLS context."""
    return ssl.create_default_context(cafile=ca_bundle)


def assert_tls_verification_enabled(context: ssl.SSLContext) -> bool:
    """Reject a context that does not verify certificates and hostnames."""
    if context.verify_mode != ssl.CERT_REQUIRED or not context.check_hostname:
        raise ValueError("TLS verification is required")
    return True
