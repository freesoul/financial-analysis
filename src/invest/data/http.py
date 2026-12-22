"""Cached HTTP client with rate limiting and secret-redacted response snapshots."""

import gzip
import hashlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from ..errors import ProviderError


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _from_iso(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ProviderError("timestamp requires an explicit timezone")
    return parsed.astimezone(UTC)


_SECRET_QUERY_KEYS = {"access_key", "api_token", "apikey", "api_key", "token"}


def sanitize_url(url: str) -> str:
    """Redact API keys from URL query parameters."""
    parts = urllib.parse.urlsplit(url)
    if not parts.query:
        return url
    query = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    sanitized = [(key, "REDACTED" if key.lower() in _SECRET_QUERY_KEYS else value) for key, value in query]
    return urllib.parse.urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urllib.parse.urlencode(sanitized), parts.fragment)
    )


@dataclass(frozen=True)
class HttpResponse:
    """Cached or live HTTP response with digest and timestamp."""

    url: str
    status: int
    content_type: str
    body: bytes
    retrieved_at: datetime
    sha256: str
    from_cache: bool

    def text(self) -> str:
        """Decode the response body as text."""
        return self.body.decode("utf-8", errors="replace")

    def json(self) -> dict:
        """Decode the response body as JSON."""
        try:
            return json.loads(self.body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProviderError(f"invalid JSON response from {self.url}: {exc}") from exc


class Transport(Protocol):
    """Protocol for executing HTTP requests."""

    def request(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes | None,
        timeout: float,
    ) -> tuple[int, str, bytes]:
        """Execute an HTTP request through the transport."""
        ...


class UrllibTransport:
    """Standard-library HTTP transport."""

    def request(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes | None,
        timeout: float,
    ) -> tuple[int, str, bytes]:
        """Execute an HTTP request through the transport."""
        request = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                data = response.read()
                encoding = response.headers.get("Content-Encoding", "").lower()
                if encoding == "gzip" or data[:2] == b"\x1f\x8b":
                    data = gzip.decompress(data)
                content_type = response.headers.get("Content-Type", "")
                return response.status, content_type, data
        except urllib.error.HTTPError as exc:
            data = exc.read()
            content_type = exc.headers.get("Content-Type", "") if exc.headers else ""
            return exc.code, content_type, data
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ProviderError(f"request failed for {url}: {exc}") from exc


class ResponseStore:
    """File-backed store for raw HTTP response snapshots."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory

    @staticmethod
    def cache_key(method: str, url: str, body: bytes | None) -> str:
        """Return the deterministic cache key for a request."""
        material = f"{method}|{url}|".encode()
        material += _sha256(body).encode("ascii") if body else b""
        return _sha256(material)

    def load(self, key: str) -> HttpResponse | None:
        """Load a recorded snapshot or value from disk."""
        meta_path = self.directory / f"{key}.json"
        body_path = self.directory / f"{key}.body"
        if not meta_path.exists() or not body_path.exists():
            return None
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        body = body_path.read_bytes()
        if _sha256(body) != meta.get("sha256"):
            return None
        return HttpResponse(
            url=meta["url"],
            status=int(meta["status"]),
            content_type=meta.get("content_type", ""),
            body=body,
            retrieved_at=_from_iso(meta["retrieved_at"]),
            sha256=meta["sha256"],
            from_cache=True,
        )

    def save(
        self,
        key: str,
        method: str,
        url: str,
        status: int,
        content_type: str,
        body: bytes,
        retrieved_at: datetime,
    ) -> HttpResponse:
        """Persist an HTTP response snapshot to disk."""
        self.directory.mkdir(parents=True, exist_ok=True)
        safe_url = sanitize_url(url)
        digest = _sha256(body)
        body_path = self.directory / f"{key}.body"
        meta_path = self.directory / f"{key}.json"
        body_path.write_bytes(body)
        meta = {
            "method": method,
            "url": safe_url,
            "status": status,
            "content_type": content_type,
            "retrieved_at": _iso(retrieved_at),
            "sha256": digest,
        }
        meta_path.write_text(json.dumps(meta, sort_keys=True, indent=2), encoding="utf-8")
        return HttpResponse(
            url=safe_url,
            status=status,
            content_type=content_type,
            body=body,
            retrieved_at=retrieved_at,
            sha256=digest,
            from_cache=False,
        )


class CachedHttpClient:
    """HTTP client with response caching, rate limiting and URL redaction."""

    def __init__(
        self,
        transport: Transport | None = None,
        cache_dir: Path | None = None,
        user_agent: str = "PersonalResearchInvest/0.1",
        min_interval_seconds: float = 0.25,
        timeout: float = 30.0,
        clock=_utc_now,
        sleep=time.sleep,
    ) -> None:
        self.transport = transport or UrllibTransport()
        self.store = ResponseStore(cache_dir) if cache_dir is not None else None
        self.user_agent = user_agent
        self.min_interval_seconds = min_interval_seconds
        self.timeout = timeout
        self.clock = clock
        self.sleep = sleep
        self.external_calls = 0
        self.cache_hits = 0
        self._last_request_by_host: dict[str, float] = {}
        self._monotonic = time.monotonic

    def request(
        self,
        method: str,
        url: str,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> HttpResponse:
        """Execute an HTTP request through the transport."""
        key = ResponseStore.cache_key(method, url, body)
        if self.store is not None:
            cached = self.store.load(key)
            if cached is not None:
                self.cache_hits += 1
                return cached
        host = urllib.parse.urlparse(url).hostname or ""
        now = self._monotonic()
        last = self._last_request_by_host.get(host)
        if last is not None and self.min_interval_seconds > 0:
            wait = self.min_interval_seconds - (now - last)
            if wait > 0:
                self.sleep(wait)
        request_headers = {
            "User-Agent": self.user_agent,
            "Accept": "application/json",
        }
        if body is not None:
            request_headers["Content-Type"] = "application/json"
        if headers:
            request_headers.update(headers)
        self._last_request_by_host[host] = self._monotonic()
        status, content_type, response_body = self.transport.request(method, url, request_headers, body, self.timeout)
        self.external_calls += 1
        retrieved_at = self.clock()
        if self.store is not None:
            return self.store.save(
                key,
                method,
                url,
                status,
                content_type,
                response_body,
                retrieved_at,
            )
        return HttpResponse(
            url=sanitize_url(url),
            status=status,
            content_type=content_type,
            body=response_body,
            retrieved_at=retrieved_at,
            sha256=_sha256(response_body),
            from_cache=False,
        )

    def get(self, url: str, headers: dict[str, str] | None = None) -> HttpResponse:
        """Get a cached or freshly fetched item."""
        return self.request("GET", url, headers=headers)

    def get_json(self, url: str, headers: dict[str, str] | None = None) -> dict:
        """Fetch and decode a JSON document."""
        response = self.get(url, headers=headers)
        if response.status < 200 or response.status >= 300:
            raise ProviderError(f"HTTP {response.status} from {sanitize_url(url)}")
        return response.json()

    def post_json(
        self,
        url: str,
        payload: object,
        headers: dict[str, str] | None = None,
    ) -> HttpResponse:
        """Send a JSON POST request through the cache."""
        body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return self.request("POST", url, body=body, headers=headers)
