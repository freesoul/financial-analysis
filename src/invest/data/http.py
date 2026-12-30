"""Resilient cached HTTP client with provider policies and monitoring."""

import contextlib
import gzip
import hashlib
import http.client
import json
import os
import random
import threading
import time
import urllib.parse
import uuid
from concurrent.futures import Future
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Protocol

from ..artifacts import iso_utc, iso_utc_optional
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
from .resilience import CircuitBreaker, HttpMetrics, QuotaStore, RateLimiter, shared_quota_path


def _utc_now() -> datetime:
    """Return the current UTC time."""
    return datetime.now(UTC)


def _sha256(data: bytes) -> str:
    """Return the SHA-256 hex digest of bytes."""
    return hashlib.sha256(data).hexdigest()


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
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, urllib.parse.urlencode(sanitized), parts.fragment))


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
            "retrieved_at": iso_utc(self.retrieved_at),
            "fresh_until": iso_utc_optional(self.fresh_until),
            "stale_until": iso_utc_optional(self.stale_until),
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


class OfflineViolation(RuntimeError):
    """Raised when an offline run attempts an external network request.

    Offline mode replays only recorded caches; any request that would leave the machine fails explicitly
    rather than silently going live.
    """


class OfflineTransport:
    """Transport that forbids all external network requests (offline / hermetic development)."""

    def request(self, method: str, url: str, headers: dict[str, str], body: bytes | None, timeout) -> tuple[int, str, bytes]:
        """Fail explicitly: offline mode must never contact an external provider."""
        raise OfflineViolation(f"offline: external request blocked: {method} {sanitize_url(url)}")


def offline_mode_requested() -> bool:
    """Return True when the INVEST_OFFLINE env flag is set (offline/hermetic development)."""
    return str(os.environ.get("INVEST_OFFLINE", "")).strip().lower() in {"1", "true", "yes", "on"}


#: Providers whose requests are authenticated paid AI calls (no redirect following with
#: credentials, no auth-denial/redirect cache persistence, no automatic POST retries).
AI_HTTP_PROVIDERS = frozenset({"openai", "openrouter"})
_AI_HOSTS = frozenset({"api.openai.com", "openrouter.ai"})
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})


def _url_origin(url: str) -> tuple[str, str, int]:
    parts = urllib.parse.urlsplit(url)
    scheme = (parts.scheme or "http").lower()
    port = parts.port or (443 if scheme == "https" else 80)
    return scheme, (parts.hostname or "").lower(), port


def _should_follow_redirect(method: str, current_url: str, next_url: str, headers: dict[str, str]) -> bool:
    """Whether an authenticated request may follow a redirect.

    Credentials must never leak cross-origin: an ``Authorization`` header is never forwarded to a
    different origin, authenticated AI-host requests are never redirected (a redirected paid POST
    is ambiguous), and non-idempotent authenticated methods are never redirected either.
    Unauthenticated requests keep the historical follow behaviour.
    """
    has_auth = any(str(key).lower() == "authorization" for key in headers)
    if not has_auth:
        return True
    if _url_origin(next_url) != _url_origin(current_url):
        return False
    if (urllib.parse.urlsplit(current_url).hostname or "").lower() in _AI_HOSTS:
        return False
    return method.upper() in {"GET", "HEAD"}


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
            if status in _REDIRECT_STATUSES and "location" in response_headers:
                next_url = urllib.parse.urljoin(current_url, response_headers["location"])
                if not _should_follow_redirect(current_method, current_url, next_url, headers):
                    # Return the redirect unfollowed (credentials stay on the original origin and
                    # no ambiguous redirected paid request is issued); callers surface the status.
                    if response_headers.get("content-encoding", "").lower() == "gzip" or data[:2] == b"\x1f\x8b":
                        data = gzip.decompress(data)
                    return status, content_type, data, response_headers
                current_url = next_url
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

    def delete(self, key: str) -> None:
        """Remove a cached response snapshot (used to evict entries after an AI auth denial)."""
        for suffix in (".json", ".body"):
            with contextlib.suppress(OSError):
                (self.directory / f"{key}{suffix}").unlink(missing_ok=True)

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
        temp_suffix = f".{uuid.uuid4().hex}.tmp"
        temp_body = self.directory / f"{key}.body{temp_suffix}"
        temp_meta = self.directory / f"{key}.json{temp_suffix}"
        temp_body.write_bytes(response.body)
        temp_body.replace(body_path)
        meta = {
            "method": method,
            "url": safe_url,
            "status": response.status,
            "content_type": response.content_type,
            "retrieved_at": iso_utc(response.retrieved_at),
            "sha256": digest,
            "provider": response.provider,
            "fresh_until": iso_utc_optional(fresh_until),
            "stale_until": iso_utc_optional(stale_until),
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
        metrics_path: Path | None = None,
        random_source: random.Random | None = None,
    ) -> None:
        """Initialize the client with optional cache and policy overrides."""
        self.transport = transport or (OfflineTransport() if offline_mode_requested() else UrllibTransport())
        self.store = ResponseStore(cache_dir) if cache_dir is not None else None
        self.user_agent = user_agent
        self.min_interval_seconds = min_interval_seconds
        self.timeout = timeout
        self.clock = clock
        self.sleep = sleep
        self._monotonic = monotonic
        self.policies = policies or {}
        # Hermetic offline replay is read-only for cache metadata: metrics stay in-memory and quota counters
        # are not persisted/consumed (no external call is possible).
        offline_replay = isinstance(self.transport, OfflineTransport)
        self._explicit_quota_path = quota_path is not None
        self.quota_path = None if offline_replay else (quota_path or (cache_dir / "quotas.json" if cache_dir is not None else None))
        self.quotas = QuotaStore(self.quota_path)
        self._provider_quotas: dict[str, QuotaStore] = {}
        if not offline_replay and not self._explicit_quota_path:
            for provider in ("equibles",):
                shared_path = shared_quota_path(provider)
                if shared_path is not None:
                    self._provider_quotas[provider] = QuotaStore(shared_path)
        if metrics_path is None and cache_dir is not None and not offline_replay:
            metrics_path = cache_dir / "metrics.json"
        self.metrics_path = None if offline_replay else metrics_path
        self.metrics_collector = HttpMetrics(self.metrics_path, clock)
        self.random = random_source or random.Random()
        self._rate_limiter = RateLimiter()
        self._breakers: dict[str, CircuitBreaker] = {}
        self._breakers_lock = threading.Lock()
        self._semaphores: dict[str, threading.BoundedSemaphore] = {}
        self._semaphores_lock = threading.Lock()
        self._inflight: dict[str, Future] = {}
        self._inflight_lock = threading.Lock()

    def quota_store(self, provider: str) -> QuotaStore:
        """Return the quota store for a provider (account-wide for shared providers)."""
        return self._provider_quotas.get(provider, self.quotas)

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

    def _breaker(self, provider: str) -> CircuitBreaker:
        with self._breakers_lock:
            if provider not in self._breakers:
                self._breakers[provider] = CircuitBreaker()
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
        if response.status in (402, 429):
            raise QuotaExhaustedError(
                f"HTTP {response.status} quota/plan-entitlement response from {url}",
                retry_after_seconds=response.retry_after_seconds,
            )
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
        if status in (402, 429):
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
        freshness_seconds: float | None = None,
    ) -> tuple[HttpResponse | None, HttpResponse | None]:
        if self.store is None:
            return None, None
        cached = self.store.load(key)
        if cached is None:
            return None, None
        if provider in AI_HTTP_PROVIDERS and (cached.status in (401, 403) or cached.status in _REDIRECT_STATUSES):
            # Auth denials and unfollowed redirects for authenticated AI are never served from
            # cache, including entries persisted by older versions. Offline checks only ignore
            # them (caches are read-only offline); online runs evict them on sight.
            if not (offline_mode_requested() or isinstance(self.transport, OfflineTransport)):
                self.store.delete(key)
            return None, None
        cached = replace(cached, provider=provider)
        fresh_until = cached.fresh_until or (cached.retrieved_at + timedelta(seconds=policy.freshness_seconds))
        if freshness_seconds is not None and not cached.negative_cache:
            endpoint_fresh_until = cached.retrieved_at + timedelta(seconds=freshness_seconds)
            fresh_until = min(fresh_until, endpoint_fresh_until)
        stale_until = cached.stale_until or (cached.retrieved_at + timedelta(seconds=policy.stale_retention_seconds))
        if now <= fresh_until:
            cached = replace(cached, from_cache=True, fresh_until=fresh_until, stale_until=stale_until)
            return cached, None
        if isinstance(self.transport, OfflineTransport):
            # Hermetic replay: offline never re-queries a provider, so serve the recorded response even if
            # its freshness window has passed (and even a recorded negative response), reproducing the
            # recorded run deterministically regardless of wall-clock.
            offline_cached = replace(
                cached,
                from_cache=True,
                stale=True,
                stale_reason="offline_replay",
                fresh_until=fresh_until,
                stale_until=stale_until,
            )
            return offline_cached, None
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
        if response.provider in AI_HTTP_PROVIDERS and (response.status in (401, 403) or response.status in _REDIRECT_STATUSES):
            # Never persist an AI auth denial or an unfollowed redirect: both are credential /
            # routing state that must be re-evaluated live on the next identical request.
            return replace(response, fresh_until=None, stale_until=None, negative_cache=False)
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
        breaker: CircuitBreaker,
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
            self.quota_store(provider).consume(provider, policy, self.clock())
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
        breaker: CircuitBreaker,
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
        breaker: CircuitBreaker,
        stale_candidate: HttpResponse | None,
        retry_after: float | None,
    ) -> tuple[HttpResponse | None, bool]:
        status = response.status
        breaker.record_failure(policy, self._monotonic())
        error_name = "QuotaExhaustedError" if status == 429 else "TransientProviderError"
        self.metrics_collector.record_error(provider, error_name)
        error = (
            QuotaExhaustedError(f"HTTP 429 from {sanitize_url(response.url)}", retry_after_seconds=retry_after)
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
        breaker: CircuitBreaker,
    ) -> HttpResponse:
        breaker.record_success()
        status = response.status
        if status in (401, 403):
            self.metrics_collector.record_error(provider, "AuthenticationError")
        elif status in (404, 410):
            self.metrics_collector.record_error(provider, "MissingDataError")
        elif status in (402, 429):
            self.metrics_collector.record_error(provider, "QuotaExhaustedError")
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

    def _observe_rate_limit_headers(self, provider: str, response: HttpResponse) -> None:
        """Persist provider-reported daily remaining quota when rate-limit headers are present."""
        headers = {str(key).lower(): value for key, value in (response.headers or {}).items()}
        if not headers:
            return

        def _int(name: str) -> int | None:
            raw = headers.get(name)
            if raw is None:
                return None
            try:
                return int(float(str(raw).strip()))
            except (TypeError, ValueError):
                return None

        remaining = _int("x-ratelimit-remaining")
        limit = _int("x-ratelimit-limit")
        reset = _int("x-ratelimit-reset")
        if remaining is None and limit is None and reset is None:
            return
        with contextlib.suppress(OSError):
            self.quota_store(provider).observe_provider_remaining(
                provider,
                remaining=remaining,
                limit=limit,
                reset=reset,
                now=response.retrieved_at,
            )

    def _perform_request(
        self,
        method: str,
        url: str,
        body: bytes | None,
        headers: dict[str, str] | None,
        provider: str | None,
        key: str,
        freshness_seconds: float | None = None,
    ) -> HttpResponse:
        provider = provider or resolve_provider(url)
        policy = self._policy(provider)
        if freshness_seconds is not None:
            policy = replace(policy, freshness_seconds=max(0.0, float(freshness_seconds)))
        if provider in AI_HTTP_PROVIDERS and method.upper() not in {"GET", "HEAD"}:
            # Paid AI POSTs are never retried automatically: a timeout/5xx after dispatch is
            # ambiguous (the request may already have been billed), so one transport attempt only.
            policy = replace(policy, max_retries=0)
        now = self.clock()
        self.metrics_collector.increment(provider, "requests")
        cached, stale_candidate = self._check_cache(key, provider, policy, now, freshness_seconds)
        if cached is not None:
            self.metrics_collector.increment(provider, "cache_hits")
            if getattr(cached, "stale", False):
                self.metrics_collector.increment(provider, "stale_served")
                self.metrics_collector.increment(provider, "stale_cache_hits")
            elif cached.negative_cache:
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
                fallback, should_retry = self._handle_transport_error(exc, attempts, policy, provider, breaker, stale_candidate)
                if should_retry:
                    continue
                return self._resolve_fallback(fallback, key, method, url, policy)
            response = replace(response, attempts=attempts)
            self._observe_rate_limit_headers(provider, response)
            retry_after = self._parse_retry_after(response.headers or {})
            if retry_after is not None:
                response = replace(response, retry_after_seconds=retry_after)
            status = response.status
            if 200 <= status < 300 or status in (401, 403):
                finalized = self._finalize_status(response, provider, breaker)
                if status in (401, 403) and provider in AI_HTTP_PROVIDERS:
                    # Auth denial: persist nothing and (online only) evict any previously cached
                    # entry for this exact request so a later identical call cannot read the old
                    # cached success. Offline caches are read-only, so checks there only ignore.
                    if self.store is not None and not (offline_mode_requested() or isinstance(self.transport, OfflineTransport)):
                        self.store.delete(key)
                    return finalized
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
        freshness_seconds: float | None = None,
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
            result = self._perform_request(method, url, body, headers, provider, key, freshness_seconds)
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
        freshness_seconds: float | None = None,
    ) -> HttpResponse:
        """Get a cached or freshly fetched item."""
        return self.request("GET", url, headers=headers, provider=provider, freshness_seconds=freshness_seconds)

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
