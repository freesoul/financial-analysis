"""Resilient cached HTTP client with provider policies and monitoring."""

import gzip
import hashlib
import http.client
import json
import random
import threading
import time
import urllib.parse
from collections import deque
from concurrent.futures import Future
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from ..errors import (
    AuthenticationError,
    CircuitOpenError,
    MissingDataError,
    ProviderError,
    QuotaExhaustedError,
    ResponseTimeoutError,
    TransientProviderError,
)
from .policies import ProviderPolicy, get_policy, resolve_provider


def _utc_now() -> datetime:
    """Return the current UTC time."""
    return datetime.now(UTC)


def _sha256(data: bytes) -> str:
    """Return the SHA-256 hex digest of bytes."""
    return hashlib.sha256(data).hexdigest()


def _iso(value: datetime) -> str:
    """Format a datetime as a UTC ISO-8601 string."""
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _from_iso(value: str) -> datetime:
    """Parse an ISO-8601 timestamp into UTC."""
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
class RequestTimeouts:
    """Connect and read timeouts for one transport request."""

    connect: float
    read: float


@dataclass(frozen=True)
class HttpResponse:
    """Cached or live HTTP response with provenance and degradation flags."""

    url: str
    status: int
    content_type: str
    body: bytes
    retrieved_at: datetime
    sha256: str
    from_cache: bool
    provider: str = "default"
    stale: bool = False
    fresh_until: datetime | None = None
    stale_until: datetime | None = None
    negative_cache: bool = False
    deduplicated: bool = False
    attempts: int = 1
    retry_after_seconds: float | None = None
    stale_reason: str | None = None
    headers: dict[str, str] | None = None

    def text(self) -> str:
        """Decode the response body as text."""
        return self.body.decode("utf-8", errors="replace")

    def json(self) -> dict:
        """Decode the response body as JSON."""
        try:
            return json.loads(self.body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProviderError(f"invalid JSON response from {self.url}: {exc}") from exc

    def metadata(self) -> dict:
        """Return acquisition provenance flags for reports and diagnostics."""
        return {
            "url": self.url,
            "status": self.status,
            "provider": self.provider,
            "from_cache": self.from_cache,
            "stale": self.stale,
            "stale_reason": self.stale_reason,
            "negative_cache": self.negative_cache,
            "deduplicated": self.deduplicated,
            "attempts": self.attempts,
            "retrieved_at": _iso(self.retrieved_at),
            "fresh_until": _iso(self.fresh_until) if self.fresh_until else None,
            "stale_until": _iso(self.stale_until) if self.stale_until else None,
        }


class Transport(Protocol):
    """Protocol for executing HTTP requests."""

    def request(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes | None,
        timeout: RequestTimeouts,
    ) -> tuple[int, str, bytes] | tuple[int, str, bytes, dict[str, str]]:
        """Execute an HTTP request through the transport."""
        ...


class UrllibTransport:
    """Standard-library HTTP transport with separate connect and read timeouts."""

    def request(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes | None,
        timeout: RequestTimeouts,
    ) -> tuple[int, str, bytes, dict[str, str]]:
        """Execute an HTTP request with connection and response timeouts."""
        current_url = url
        current_method = method
        current_body = body
        for _ in range(4):
            parts = urllib.parse.urlsplit(current_url)
            path = parts.path or "/"
            if parts.query:
                path = f"{path}?{parts.query}"
            connection_class = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
            connection = connection_class(parts.hostname, parts.port, timeout=timeout.connect)
            try:
                connection.connect()
                if connection.sock is not None:
                    connection.sock.settimeout(timeout.read)
                connection.request(current_method, path, body=current_body, headers=headers)
                response = connection.getresponse()
                data = response.read()
                response_headers = {key.lower(): value for key, value in response.getheaders()}
                status = response.status
                content_type = response.getheader("Content-Type", "")
            except TimeoutError as exc:
                raise ResponseTimeoutError(f"request timed out for {sanitize_url(url)}: {exc}") from exc
            except (OSError, http.client.HTTPException) as exc:
                raise TransientProviderError(f"request failed for {sanitize_url(url)}: {exc}") from exc
            finally:
                connection.close()
            if status in (301, 302, 303, 307, 308) and "location" in response_headers:
                current_url = urllib.parse.urljoin(current_url, response_headers["location"])
                if status == 303:
                    current_method = "GET"
                    current_body = None
                continue
            if response_headers.get("content-encoding", "").lower() == "gzip" or data[:2] == b"\x1f\x8b":
                data = gzip.decompress(data)
            return status, content_type, data, response_headers
        raise TransientProviderError(f"too many redirects for {sanitize_url(url)}")


class ResponseStore:
    """File-backed store for HTTP response snapshots and freshness metadata."""

    def __init__(self, directory: Path) -> None:
        """Initialize the store at a cache directory."""
        self.directory = directory

    @staticmethod
    def cache_key(method: str, url: str, body: bytes | None) -> str:
        """Return the deterministic cache key for a request."""
        material = f"{method}|{url}|".encode()
        material += _sha256(body).encode("ascii") if body else b""
        return _sha256(material)

    def load(self, key: str) -> HttpResponse | None:
        """Load a response snapshot from disk."""
        meta_path = self.directory / f"{key}.json"
        body_path = self.directory / f"{key}.body"
        if not meta_path.exists() or not body_path.exists():
            return None
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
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
            provider=meta.get("provider", "default"),
            fresh_until=_from_iso(meta["fresh_until"]) if meta.get("fresh_until") else None,
            stale_until=_from_iso(meta["stale_until"]) if meta.get("stale_until") else None,
            negative_cache=bool(meta.get("negative_cache", False)),
            attempts=int(meta.get("attempts", 1)),
        )

    def save(
        self,
        key: str,
        method: str,
        url: str,
        response: HttpResponse,
        *,
        fresh_until: datetime | None,
        stale_until: datetime | None,
        negative_cache: bool,
    ) -> HttpResponse:
        """Persist a response snapshot with freshness metadata."""
        self.directory.mkdir(parents=True, exist_ok=True)
        safe_url = sanitize_url(url)
        digest = _sha256(response.body)
        body_path = self.directory / f"{key}.body"
        meta_path = self.directory / f"{key}.json"
        temp_body = self.directory / f"{key}.body.tmp"
        temp_meta = self.directory / f"{key}.json.tmp"
        temp_body.write_bytes(response.body)
        temp_body.replace(body_path)
        meta = {
            "method": method,
            "url": safe_url,
            "status": response.status,
            "content_type": response.content_type,
            "retrieved_at": _iso(response.retrieved_at),
            "sha256": digest,
            "provider": response.provider,
            "fresh_until": _iso(fresh_until) if fresh_until else None,
            "stale_until": _iso(stale_until) if stale_until else None,
            "negative_cache": negative_cache,
            "attempts": response.attempts,
        }
        temp_meta.write_text(json.dumps(meta, sort_keys=True, indent=2), encoding="utf-8")
        temp_meta.replace(meta_path)
        return replace(
            response,
            url=safe_url,
            sha256=digest,
            from_cache=False,
            fresh_until=fresh_until,
            stale_until=stale_until,
            negative_cache=negative_cache,
        )


class QuotaStore:
    """Persistent per-provider daily and monthly API quota counters."""

    def __init__(self, path: Path | None = None) -> None:
        """Initialize counters from an optional JSON file."""
        self.path = path
        self._lock = threading.Lock()
        self._data: dict[str, dict[str, Any]] = {}
        if path is not None and path.exists():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    self._data = loaded
            except (OSError, json.JSONDecodeError):
                self._data = {}

    def consume(
        self,
        provider: str,
        policy: ProviderPolicy,
        now: datetime,
        amount: int = 1,
    ) -> None:
        """Reserve quota before an external call or raise QuotaExhaustedError."""
        with self._lock:
            day_key = now.astimezone(UTC).date().isoformat()
            month_key = now.astimezone(UTC).strftime("%Y-%m")
            state = self._data.setdefault(
                provider,
                {"day": day_key, "day_count": 0, "month": month_key, "month_count": 0},
            )
            if state.get("day") != day_key:
                state["day"] = day_key
                state["day_count"] = 0
            if state.get("month") != month_key:
                state["month"] = month_key
                state["month_count"] = 0
            if policy.daily_quota is not None and state["day_count"] + amount > policy.daily_quota:
                raise QuotaExhaustedError(
                    f"daily quota exhausted for {provider}: {state['day_count']}/{policy.daily_quota}"
                )
            if policy.monthly_quota is not None and state["month_count"] + amount > policy.monthly_quota:
                raise QuotaExhaustedError(
                    f"monthly quota exhausted for {provider}: {state['month_count']}/{policy.monthly_quota}"
                )
            state["day_count"] += amount
            state["month_count"] += amount
            self._persist()

    def _persist(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self._data, sort_keys=True, indent=2), encoding="utf-8")

    def snapshot(self) -> dict:
        """Return a copy of quota counters."""
        with self._lock:
            return json.loads(json.dumps(self._data))


class HttpMetrics:
    """Thread-safe request, latency, error, cache and cost metrics collector."""

    def __init__(self) -> None:
        """Initialize empty metrics."""
        self._lock = threading.Lock()
        self._data: dict[str, dict[str, Any]] = {}

    @staticmethod
    def _blank() -> dict[str, Any]:
        return {
            "requests": 0,
            "external_calls": 0,
            "retries": 0,
            "cache_hits": 0,
            "fresh_cache_hits": 0,
            "stale_cache_hits": 0,
            "negative_cache_hits": 0,
            "deduplicated_requests": 0,
            "stale_served": 0,
            "errors": 0,
            "errors_by_type": {},
            "latency_ms_total": 0.0,
            "quota_rejections": 0,
            "circuit_rejections": 0,
            "estimated_cost_eur": 0.0,
        }

    def increment(self, provider: str, field: str, amount: int | float = 1) -> None:
        """Increment one metric field for a provider."""
        with self._lock:
            entry = self._data.setdefault(provider, self._blank())
            entry[field] += amount

    def record_error(self, provider: str, error_name: str) -> None:
        """Record a classified error for a provider."""
        with self._lock:
            entry = self._data.setdefault(provider, self._blank())
            entry["errors"] += 1
            errors_by_type = entry["errors_by_type"]
            errors_by_type[error_name] = errors_by_type.get(error_name, 0) + 1

    def add_latency(self, provider: str, latency_ms: float) -> None:
        """Record external-call latency in milliseconds."""
        with self._lock:
            entry = self._data.setdefault(provider, self._blank())
            entry["latency_ms_total"] += latency_ms

    def snapshot(self) -> dict:
        """Return serializable metrics with per-provider and total rows."""
        with self._lock:
            rows = json.loads(json.dumps(self._data))
        totals = self._blank()
        for row in rows.values():
            for field, value in row.items():
                if field == "errors_by_type":
                    for name, count in value.items():
                        totals["errors_by_type"][name] = totals["errors_by_type"].get(name, 0) + count
                else:
                    totals[field] += value
        return {"providers": rows, "totals": totals}


class _RateLimiter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._timestamps: dict[str, deque[float]] = {}
        self._last: dict[str, float] = {}

    def wait_time(self, provider: str, policy: ProviderPolicy, now: float) -> float:
        """Return required wait before sending a request to a provider."""
        with self._lock:
            wait = 0.0
            last = self._last.get(provider)
            if last is not None and policy.min_interval_seconds > 0:
                wait = max(wait, policy.min_interval_seconds - (now - last))
            timestamps = self._timestamps.setdefault(provider, deque())
            while timestamps and now - timestamps[0] >= 60.0:
                timestamps.popleft()
            if policy.requests_per_minute is not None and len(timestamps) >= policy.requests_per_minute:
                wait = max(wait, 60.0 - (now - timestamps[0]))
            return max(0.0, wait)

    def record(self, provider: str, now: float) -> None:
        """Record a request timestamp for a provider."""
        with self._lock:
            timestamps = self._timestamps.setdefault(provider, deque())
            timestamps.append(now)
            self._last[provider] = now


class _CircuitBreaker:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state = "closed"
        self._failures = 0
        self._opened_at = 0.0
        self._half_open_in_flight = False

    def before_request(self, policy: ProviderPolicy, now: float) -> None:
        """Allow a request or raise CircuitOpenError when the circuit is open."""
        with self._lock:
            if self._state == "open":
                if now - self._opened_at >= policy.circuit_cooldown_seconds:
                    self._state = "half_open"
                    self._half_open_in_flight = True
                    return
                raise CircuitOpenError(
                    f"circuit open for {policy.provider}; cooldown remaining "
                    f"{policy.circuit_cooldown_seconds - (now - self._opened_at):.1f}s"
                )
            if self._state == "half_open":
                if self._half_open_in_flight:
                    raise CircuitOpenError(f"circuit half-open probe already active for {policy.provider}")
                self._half_open_in_flight = True

    def record_success(self) -> None:
        """Close the circuit after a successful provider response."""
        with self._lock:
            self._state = "closed"
            self._failures = 0
            self._half_open_in_flight = False

    def record_failure(self, policy: ProviderPolicy, now: float) -> None:
        """Count a failed attempt and open the circuit at threshold."""
        with self._lock:
            if self._state == "half_open":
                self._state = "open"
                self._opened_at = now
                self._half_open_in_flight = False
                return
            self._failures += 1
            if self._failures >= policy.circuit_failure_threshold:
                self._state = "open"
                self._opened_at = now


class CachedHttpClient:
    """HTTP client with policies, quotas, retries, cache, circuit breakers and metrics."""

    def __init__(
        self,
        transport: Transport | None = None,
        cache_dir: Path | None = None,
        user_agent: str = "PersonalResearchInvest/0.1",
        min_interval_seconds: float | None = None,
        timeout: float | None = None,
        clock=_utc_now,
        sleep=time.sleep,
        monotonic=time.monotonic,
        policies: dict[str, ProviderPolicy] | None = None,
        quota_path: Path | None = None,
        random_source: random.Random | None = None,
    ) -> None:
        """Initialize the client with optional cache and policy overrides."""
        self.transport = transport or UrllibTransport()
        self.store = ResponseStore(cache_dir) if cache_dir is not None else None
        self.user_agent = user_agent
        self.min_interval_seconds = min_interval_seconds
        self.timeout = timeout
        self.clock = clock
        self.sleep = sleep
        self._monotonic = monotonic
        self.policies = policies or {}
        self.quota_path = quota_path or (cache_dir / "quotas.json" if cache_dir is not None else None)
        self.quotas = QuotaStore(self.quota_path)
        self.metrics_collector = HttpMetrics()
        self.random = random_source or random.Random()
        self._rate_limiter = _RateLimiter()
        self._breakers: dict[str, _CircuitBreaker] = {}
        self._breakers_lock = threading.Lock()
        self._semaphores: dict[str, threading.BoundedSemaphore] = {}
        self._semaphores_lock = threading.Lock()
        self._inflight: dict[str, Future] = {}
        self._inflight_lock = threading.Lock()

    @property
    def external_calls(self) -> int:
        """Return total external transport attempts."""
        return self.metrics_collector.snapshot()["totals"]["external_calls"]

    @property
    def cache_hits(self) -> int:
        """Return total cache-served responses."""
        return self.metrics_collector.snapshot()["totals"]["cache_hits"]

    def metrics(self) -> dict:
        """Return acquisition metrics for all providers and totals."""
        return self.metrics_collector.snapshot()

    def _policy(self, provider: str) -> ProviderPolicy:
        policy = get_policy(provider, self.policies)
        if self.min_interval_seconds is not None:
            policy = replace(policy, min_interval_seconds=self.min_interval_seconds)
        if self.timeout is not None:
            policy = replace(
                policy,
                connect_timeout_seconds=min(policy.connect_timeout_seconds, self.timeout),
                read_timeout_seconds=self.timeout,
            )
        return policy

    def _breaker(self, provider: str) -> _CircuitBreaker:
        with self._breakers_lock:
            if provider not in self._breakers:
                self._breakers[provider] = _CircuitBreaker()
            return self._breakers[provider]

    def _semaphore(self, provider: str, policy: ProviderPolicy) -> threading.BoundedSemaphore:
        with self._semaphores_lock:
            if provider not in self._semaphores:
                self._semaphores[provider] = threading.BoundedSemaphore(max(1, policy.max_concurrency))
            return self._semaphores[provider]

    def raise_for_status(self, response: HttpResponse) -> None:
        """Raise a classified exception for a non-success HTTP status."""
        if 200 <= response.status < 300:
            return
        url = sanitize_url(response.url)
        if response.status in (401, 403):
            raise AuthenticationError(f"HTTP {response.status} authentication/authorization error from {url}")
        if response.status in (404, 410):
            raise MissingDataError(f"HTTP {response.status} missing data from {url}")
        if response.status == 429:
            raise QuotaExhaustedError(f"HTTP 429 quota/throttling response from {url}")
        if response.status in (408, 425) or response.status >= 500:
            raise TransientProviderError(f"HTTP {response.status} transient error from {url}")
        raise ProviderError(f"HTTP {response.status} from {url}")

    def _parse_retry_after(self, headers: dict[str, str]) -> float | None:
        raw = headers.get("retry-after")
        if not raw:
            return None
        try:
            return max(0.0, float(raw))
        except ValueError:
            try:
                parsed = datetime.strptime(raw, "%a, %d %b %Y %H:%M:%S %Z").replace(tzinfo=UTC)
            except ValueError:
                return None
            return max(0.0, (parsed - self.clock()).total_seconds())

    def _negative_ttl(
        self,
        policy: ProviderPolicy,
        status: int,
        retry_after: float | None,
    ) -> float:
        if status in (401, 403):
            return policy.negative_ttl_auth_seconds
        if status in (404, 410):
            return policy.negative_ttl_missing_seconds
        if status == 429:
            return max(policy.negative_ttl_quota_seconds, retry_after or 0.0)
        if status in (408, 425) or status >= 500:
            return policy.negative_ttl_transient_seconds
        if 400 <= status < 500:
            return policy.negative_ttl_missing_seconds
        return 0.0

    def _check_cache(
        self,
        key: str,
        provider: str,
        policy: ProviderPolicy,
        now: datetime,
    ) -> tuple[HttpResponse | None, HttpResponse | None]:
        if self.store is None:
            return None, None
        cached = self.store.load(key)
        if cached is None:
            return None, None
        cached = replace(cached, provider=provider)
        fresh_until = cached.fresh_until or (cached.retrieved_at + timedelta(seconds=policy.freshness_seconds))
        stale_until = cached.stale_until or (cached.retrieved_at + timedelta(seconds=policy.stale_retention_seconds))
        if now <= fresh_until:
            cached = replace(cached, from_cache=True, fresh_until=fresh_until, stale_until=stale_until)
            return cached, None
        if not cached.negative_cache and now <= stale_until:
            return None, replace(
                cached,
                from_cache=True,
                stale=True,
                fresh_until=fresh_until,
                stale_until=stale_until,
            )
        return None, None

    def _save_response(
        self,
        key: str,
        method: str,
        url: str,
        response: HttpResponse,
        policy: ProviderPolicy,
    ) -> HttpResponse:
        now = response.retrieved_at
        is_negative = not 200 <= response.status < 300
        if is_negative:
            ttl = self._negative_ttl(policy, response.status, response.retry_after_seconds)
            fresh_until = now + timedelta(seconds=ttl) if ttl > 0 else None
            stale_until = fresh_until
        else:
            fresh_until = now + timedelta(seconds=policy.freshness_seconds)
            stale_until = now + timedelta(seconds=policy.stale_retention_seconds)
        if self.store is None:
            return replace(
                response,
                fresh_until=fresh_until,
                stale_until=stale_until,
                negative_cache=is_negative,
            )
        return self.store.save(
            key,
            method,
            url,
            response,
            fresh_until=fresh_until,
            stale_until=stale_until,
            negative_cache=is_negative,
        )

    def _stale_fallback(
        self,
        stale_candidate: HttpResponse | None,
        policy: ProviderPolicy,
        reason: str,
        provider: str,
    ) -> HttpResponse | None:
        if stale_candidate is None or not policy.allow_stale_on_error:
            return None
        self.metrics_collector.increment(provider, "stale_served")
        self.metrics_collector.increment(provider, "cache_hits")
        self.metrics_collector.increment(provider, "stale_cache_hits")
        return replace(stale_candidate, stale=True, stale_reason=reason)

    def _call_transport(
        self,
        method: str,
        url: str,
        request_headers: dict[str, str],
        body: bytes | None,
        provider: str,
        policy: ProviderPolicy,
    ) -> HttpResponse:
        semaphore = self._semaphore(provider, policy)
        with semaphore:
            start = self._monotonic()
            self.metrics_collector.increment(provider, "external_calls")
            if policy.cost_per_request_eur:
                self.metrics_collector.increment(provider, "estimated_cost_eur", policy.cost_per_request_eur)
            try:
                raw = self.transport.request(
                    method,
                    url,
                    request_headers,
                    body,
                    RequestTimeouts(policy.connect_timeout_seconds, policy.read_timeout_seconds),
                )
            except ResponseTimeoutError:
                self.metrics_collector.add_latency(provider, (self._monotonic() - start) * 1000.0)
                raise
            except TransientProviderError:
                self.metrics_collector.add_latency(provider, (self._monotonic() - start) * 1000.0)
                raise
            except ProviderError as exc:
                self.metrics_collector.add_latency(provider, (self._monotonic() - start) * 1000.0)
                raise TransientProviderError(str(exc)) from exc
            latency_ms = (self._monotonic() - start) * 1000.0
        self.metrics_collector.add_latency(provider, latency_ms)
        if len(raw) == 4:
            status, content_type, response_body, response_headers = raw
        else:
            status, content_type, response_body = raw
            response_headers = {}
        retrieved_at = self.clock()
        return HttpResponse(
            url=sanitize_url(url),
            status=int(status),
            content_type=content_type,
            body=response_body,
            retrieved_at=retrieved_at,
            sha256=_sha256(response_body),
            from_cache=False,
            provider=provider,
            headers=response_headers,
        )

    def _request_headers(
        self,
        body: bytes | None,
        headers: dict[str, str] | None,
    ) -> dict[str, str]:
        request_headers = {"User-Agent": self.user_agent, "Accept": "application/json"}
        if body is not None:
            request_headers["Content-Type"] = "application/json"
        if headers:
            request_headers.update(headers)
        return request_headers

    def _prepare_attempt(
        self,
        provider: str,
        policy: ProviderPolicy,
        breaker: _CircuitBreaker,
        stale_candidate: HttpResponse | None,
    ) -> HttpResponse | None:
        try:
            breaker.before_request(policy, self._monotonic())
        except CircuitOpenError as exc:
            self.metrics_collector.increment(provider, "circuit_rejections")
            self.metrics_collector.record_error(provider, "CircuitOpenError")
            fallback = self._stale_fallback(stale_candidate, policy, "circuit_open", provider)
            if fallback is not None:
                return fallback
            raise exc from None
        try:
            self.quotas.consume(provider, policy, self.clock())
        except QuotaExhaustedError as exc:
            self.metrics_collector.increment(provider, "quota_rejections")
            self.metrics_collector.record_error(provider, "QuotaExhaustedError")
            fallback = self._stale_fallback(stale_candidate, policy, "local_quota_exhausted", provider)
            if fallback is not None:
                return fallback
            raise exc from None
        wait = self._rate_limiter.wait_time(provider, policy, self._monotonic())
        if wait > 0:
            self.sleep(wait)
        self._rate_limiter.record(provider, self._monotonic())
        return None

    def _retry_backoff(
        self,
        policy: ProviderPolicy,
        attempts: int,
        retry_after: float | None = None,
    ) -> float:
        base = min(
            policy.backoff_max_seconds,
            policy.backoff_base_seconds * (2 ** (attempts - 1)),
        )
        delay = max(base, retry_after or 0.0)
        delay = min(delay, policy.max_retry_after_seconds, policy.backoff_max_seconds)
        if delay > 0:
            self.sleep(delay + self.random.uniform(0.0, policy.jitter_seconds))
        return delay

    def _handle_transport_error(
        self,
        exc: ProviderError,
        attempts: int,
        policy: ProviderPolicy,
        provider: str,
        breaker: _CircuitBreaker,
        stale_candidate: HttpResponse | None,
    ) -> tuple[HttpResponse | None, bool]:
        breaker.record_failure(policy, self._monotonic())
        self.metrics_collector.record_error(provider, type(exc).__name__)
        if attempts <= policy.max_retries:
            self._retry_backoff(policy, attempts)
            return None, True
        fallback = self._stale_fallback(stale_candidate, policy, type(exc).__name__, provider)
        if fallback is not None:
            return fallback, False
        raise exc

    def _handle_transient_response(
        self,
        response: HttpResponse,
        attempts: int,
        policy: ProviderPolicy,
        provider: str,
        breaker: _CircuitBreaker,
        stale_candidate: HttpResponse | None,
        retry_after: float | None,
    ) -> tuple[HttpResponse | None, bool]:
        status = response.status
        breaker.record_failure(policy, self._monotonic())
        error_name = "QuotaExhaustedError" if status == 429 else "TransientProviderError"
        self.metrics_collector.record_error(provider, error_name)
        error = (
            QuotaExhaustedError(f"HTTP 429 from {sanitize_url(response.url)}")
            if status == 429
            else TransientProviderError(f"HTTP {status} from {sanitize_url(response.url)}")
        )
        if status == 429 and retry_after is not None and retry_after > policy.max_retry_after_seconds:
            fallback = self._stale_fallback(stale_candidate, policy, "retry_after_too_long", provider)
            if fallback is not None:
                return fallback, False
            raise error
        if attempts <= policy.max_retries:
            self._retry_backoff(policy, attempts, retry_after)
            return None, True
        fallback = self._stale_fallback(stale_candidate, policy, type(error).__name__, provider)
        if fallback is not None:
            return fallback, False
        return response, False

    def _finalize_status(
        self,
        response: HttpResponse,
        provider: str,
        breaker: _CircuitBreaker,
    ) -> HttpResponse:
        breaker.record_success()
        status = response.status
        if status in (401, 403):
            self.metrics_collector.record_error(provider, "AuthenticationError")
        elif status in (404, 410):
            self.metrics_collector.record_error(provider, "MissingDataError")
        elif not 200 <= status < 300:
            self.metrics_collector.record_error(provider, "ProviderError")
        return response

    def _resolve_fallback(
        self,
        fallback: HttpResponse | None,
        key: str,
        method: str,
        url: str,
        policy: ProviderPolicy,
    ) -> HttpResponse:
        if fallback is None:
            raise TransientProviderError(f"no response or stale fallback available for {sanitize_url(url)}")
        if fallback.stale or fallback.from_cache:
            return fallback
        return self._save_response(key, method, url, fallback, policy)

    def _perform_request(
        self,
        method: str,
        url: str,
        body: bytes | None,
        headers: dict[str, str] | None,
        provider: str | None,
        key: str,
    ) -> HttpResponse:
        provider = provider or resolve_provider(url)
        policy = self._policy(provider)
        now = self.clock()
        self.metrics_collector.increment(provider, "requests")
        cached, stale_candidate = self._check_cache(key, provider, policy, now)
        if cached is not None:
            self.metrics_collector.increment(provider, "cache_hits")
            if cached.negative_cache:
                self.metrics_collector.increment(provider, "negative_cache_hits")
            else:
                self.metrics_collector.increment(provider, "fresh_cache_hits")
            return cached
        breaker = self._breaker(provider)
        request_headers = self._request_headers(body, headers)
        attempts = 0
        while attempts <= policy.max_retries:
            if attempts > 0:
                self.metrics_collector.increment(provider, "retries")
            attempts += 1
            fallback = self._prepare_attempt(provider, policy, breaker, stale_candidate)
            if fallback is not None:
                return fallback
            try:
                response = self._call_transport(method, url, request_headers, body, provider, policy)
            except (ResponseTimeoutError, TransientProviderError) as exc:
                fallback, should_retry = self._handle_transport_error(
                    exc, attempts, policy, provider, breaker, stale_candidate
                )
                if should_retry:
                    continue
                return self._resolve_fallback(fallback, key, method, url, policy)
            response = replace(response, attempts=attempts)
            retry_after = self._parse_retry_after(response.headers or {})
            status = response.status
            if 200 <= status < 300 or status in (401, 403):
                finalized = self._finalize_status(response, provider, breaker)
                return self._save_response(key, method, url, finalized, policy)
            if status in (408, 425) or status >= 500 or status == 429:
                fallback, should_retry = self._handle_transient_response(
                    response,
                    attempts,
                    policy,
                    provider,
                    breaker,
                    stale_candidate,
                    retry_after,
                )
                if should_retry:
                    continue
                return self._resolve_fallback(fallback, key, method, url, policy)
            finalized = self._finalize_status(response, provider, breaker)
            return self._save_response(key, method, url, finalized, policy)
        raise ProviderError(f"request failed after retries for {sanitize_url(url)}")

    def request(
        self,
        method: str,
        url: str,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
        provider: str | None = None,
    ) -> HttpResponse:
        """Execute a request with cache, single-flight, retries and monitoring."""
        key = ResponseStore.cache_key(method, url, body)
        provider = provider or resolve_provider(url)
        with self._inflight_lock:
            inflight = self._inflight.get(key)
            if inflight is None:
                future: Future = Future()
                self._inflight[key] = future
                owner = True
            else:
                future = inflight
                owner = False
        if not owner:
            self.metrics_collector.increment(provider, "deduplicated_requests")
            result = future.result()
            return replace(result, from_cache=True, deduplicated=True)
        try:
            result = self._perform_request(method, url, body, headers, provider, key)
        except Exception as exc:
            future.set_exception(exc)
            raise
        else:
            future.set_result(result)
            return result
        finally:
            with self._inflight_lock:
                self._inflight.pop(key, None)

    def get(
        self,
        url: str,
        headers: dict[str, str] | None = None,
        provider: str | None = None,
    ) -> HttpResponse:
        """Get a cached or freshly fetched item."""
        return self.request("GET", url, headers=headers, provider=provider)

    def get_json(
        self,
        url: str,
        headers: dict[str, str] | None = None,
        provider: str | None = None,
    ) -> dict:
        """Fetch and decode a JSON document, raising classified errors."""
        response = self.get(url, headers=headers, provider=provider)
        self.raise_for_status(response)
        return response.json()

    def post_json(
        self,
        url: str,
        payload: object,
        headers: dict[str, str] | None = None,
        provider: str | None = None,
    ) -> HttpResponse:
        """Send a JSON POST request through the cache and policy layer."""
        body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return self.request("POST", url, body=body, headers=headers, provider=provider)
